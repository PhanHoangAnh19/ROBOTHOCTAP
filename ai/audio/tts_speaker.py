"""Phát lời nhắc tiếng Việt offline, tuần tự trên một worker."""

import base64
from concurrent.futures import ThreadPoolExecutor
import io
import math
import os
from math import ceil
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
from time import monotonic
import unicodedata
import wave

import requests

if __package__ == "ai.audio":
    from ai.clients.llm_client import _load_dotenv
    from ai.audio.vieneu_worker import DEFAULT_VIENEU_VOICE, VieNeuClient
    from ai.feedback.care_policy import BREAK_TEXTS, GREETING_TEXTS, WATER_TEXTS
    from ai.feedback.nudge_policy import NudgePolicy
    from ai.utils.runtime_settings import env_threshold
else:
    from clients.llm_client import _load_dotenv
    from audio.vieneu_worker import DEFAULT_VIENEU_VOICE, VieNeuClient
    from feedback.care_policy import BREAK_TEXTS, GREETING_TEXTS, WATER_TEXTS
    from feedback.nudge_policy import NudgePolicy
    from utils.runtime_settings import env_threshold

try:
    import winsound
except ImportError:
    winsound = None


REMINDER_GAP_SECONDS = 180.0
EDGE_RETRY_SECONDS = 45.0
PLAYER_RETRY_SECONDS = 60.0
CLOUD_TTS_MODELS = (
    "gemini-2.5-flash-preview-tts",
    "gemini-3.8-flash-lite-tts",
    "gemini-3.1-flash-tts-preview",
    "gemini-3.8-flash-tts",
)
REMINDERS = {
    "posture": (
        "Con thả lỏng vai rồi ngồi thẳng lên một xíu với cô nha.",
        "Mình nâng cằm nhẹ, cho lưng đỡ mỏi nha con.",
    ),
    "drowsy": (
        "Mắt con hơi mỏi rồi phải hong? Mình nghỉ một xíu nha.",
        "Con có muốn nghỉ mắt một lát với cô hong?",
    ),
    "away": (
        "Con ơi, mình quay lại bài đang làm dở nha.",
        "Con nghe cô gọi hong? Khi nào sẵn sàng, mình học tiếp nhé.",
    ),
    "no_face": (
        "Cô chưa thấy mặt con nè. Con nhìn về phía camera xíu nha.",
        "Con dịch vào giữa chút cho cô thấy con nhé.",
    ),
}


def _split_speech_sentences(text: str, min_chars: int = 12) -> list[str]:
    """Split only natural sentence boundaries, merging tiny fragments so none vanish."""
    if not isinstance(text, str):
        return []
    parts = [part.strip() for part in re.split(r"(?<=[.!?…])\s+", text.strip()) if part.strip()]
    if len(parts) < 2:
        return []
    merged: list[str] = []
    short_prefix = ""
    for part in parts:
        if len(part) < max(1, int(min_chars)):
            if merged:
                merged[-1] = f"{merged[-1]} {part}"
            else:
                short_prefix = f"{short_prefix} {part}".strip()
            continue
        if short_prefix:
            part = f"{short_prefix} {part}"
            short_prefix = ""
        merged.append(part)
    if short_prefix:
        if merged:
            merged[-1] = f"{merged[-1]} {short_prefix}"
        else:
            merged.append(short_prefix)
    return merged if len(merged) >= 2 else []


ROUTINE_TEXTS = {text for phrases in REMINDERS.values() for text in phrases}
CACHEABLE_CLOUD_TEXTS = ROUTINE_TEXTS | set(BREAK_TEXTS + GREETING_TEXTS + WATER_TEXTS)
MAX_SPOKEN_ANSWER = 260
REPEAT_CUE = "Để cô đọc chậm lại cho con nghe rõ nha. "

EDGE_PROFILE_BY_VIENEU_VOICE = {
    "Trúc Ly": ("vi-VN-HoaiMyNeural", "-5%", "+0Hz"),
    "Mỹ Duyên": ("vi-VN-HoaiMyNeural", "-8%", "-4Hz"),
    "Ái Hân": ("vi-VN-HoaiMyNeural", "+3%", "+8Hz"),
    "Minh Quân": ("vi-VN-NamMinhNeural", "-5%", "+0Hz"),
    "Anh Khôi": ("vi-VN-NamMinhNeural", "-10%", "-6Hz"),
    "Adam": ("vi-VN-NamMinhNeural", "+2%", "+5Hz"),
}


def _edge_profile(gemini_voice, salutation, vieneu_voice, vieneu_speed):
    """Chọn giới tính đúng và nhịp/cao độ Edge gần với từng profile."""
    default_voice = "vi-VN-NamMinhNeural" if salutation == "thầy" else "vi-VN-HoaiMyNeural"
    voice, rate, pitch = EDGE_PROFILE_BY_VIENEU_VOICE.get(
        vieneu_voice, (default_voice, "+0%", "+0Hz")
    )
    # Salutation là quy tắc cứng để không bao giờ đọc giọng nữ cho Thầy (hoặc ngược lại).
    voice = default_voice
    try:
        base_rate = int(rate.removesuffix("%"))
        speed_rate = round((float(vieneu_speed) - 1.0) * 50)
        combined_rate = max(-20, min(18, base_rate + speed_rate))
        rate = f"{combined_rate:+d}%"
    except (TypeError, ValueError):
        pass
    return voice, rate, pitch


def speech_text(answer):
    """Giữ chữ và ký hiệu toán, bỏ định dạng màn hình và emoji."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", answer)
    text = "".join(ch for ch in text
                   if ch not in "*`#$\ufe0f\u200d" and unicodedata.category(ch) not in ("So", "Sk"))
    text = " ".join(text.split())
    text = re.sub(r"(?<![\w-])[Rr]obot\s+(?=(?:sẽ|có|đang|nghe|nghĩ|muốn|ơi|giúp)\b)", "Cô ", text)
    if len(text) > MAX_SPOKEN_ANSWER:
        cue = "Con nghe kịp hong?"
        window = text[:MAX_SPOKEN_ANSWER - len(cue) - 2]
        boundaries = list(re.finditer(r"[.!?](?=\s)", window))
        if boundaries:
            text = window[:boundaries[-1].end()]
        else:
            text = window.rsplit(" ", 1)[0].rstrip(" ,;:.!?") + "."
        if not text.endswith("?"):
            text = f"{text} {cue}"
    return text


def is_repeat_request(text):
    normalized = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    normalized = " ".join(re.findall(r"[a-z]+", normalized))
    return normalized in {
        "doc lai", "nghe lai", "nghe khong kip", "nghe hong kip", "nhanh qua",
        "chua nghe ro", "con chua nghe ro", "con nghe hong kip", "con nghe khong kip",
        "co doc lai di", "co doc lai cho con nghe", "co oi doc lai giup con",
        "co doc lai duoc hong", "co doc lai duoc khong",
    }


_SELF_CO = re.compile(r"(?<!\w)(cô|Cô)(?!\w)")
_NEXT_WORD = re.compile(r"\s+(\w+)")
# Câu trò "Bé làm thầy": đổi máy móc sẽ thành "con làm thầy, thầy làm trò".
_TEACH_BACK_SWAPS = (("cô làm trò", "thầy làm học trò"), ("Cô làm trò", "Thầy làm học trò"))


def adapt_salutation(text, salutation):
    """Đổi "cô" robot tự xưng thành "thầy" khi đang dùng giọng thầy.

    Các câu cố định (xác nhận đã nghe, nhắc tư thế, nghỉ, đố vui, thư ba mẹ...) viết sẵn
    với "cô"; câu trả lời của LLM đã xưng đúng theo prompt nên không có "cô" tự xưng.
    Giữ nguyên "Cô"/"cô" đứng trước tên riêng (vd "Cô Lan", "cô Minh"): đó là giáo viên khác.
    """
    if salutation != "thầy" or not isinstance(text, str):
        return text
    text = unicodedata.normalize("NFC", text)
    if "ô" not in text.casefold():
        return text
    for old, new in _TEACH_BACK_SWAPS:
        text = text.replace(old, new)

    def _swap(match):
        following = _NEXT_WORD.match(text, match.end())
        if following and following.group(1)[0].isupper():
            return match.group(0)
        return "Thầy" if match.group(0)[0] == "C" else "thầy"

    return _SELF_CO.sub(_swap, text)


class VietnameseSpeaker:
    def __init__(self, enabled=True):
        self._queue = queue.Queue(maxsize=4)
        self._stop = threading.Event()
        self._repeat_lock = threading.Lock()
        self._repeat_generation = 0
        self._last_repeatable = None
        voice_gap = env_threshold("AI_REMINDER_VOICE_GAP", REMINDER_GAP_SECONDS, 60, 900)
        self._nudge_policy = NudgePolicy(quiet_gap_seconds=voice_gap)
        self._reminder_counts = {}
        self._players = []
        self._player_retry_at = 0.0
        self._engines = []
        self._vieneu = None
        self._vieneu_voice = DEFAULT_VIENEU_VOICE
        self._vieneu_speed = 1.0
        self._prefer_cloud = os.getenv("ROBOT_TTS_PREFER_CLOUD", "0") == "1"
        self._edge = None
        self._edge_player = None
        self._edge_retry_at = 0.0
        self._ready = False
        self._cloud_key = ""
        self._cloud_retry_at = 0.0
        self._cloud_model_retry_at = {}
        self._cloud_cache = {}
        self._cloud_cache_source = {}
        self.last_spoken_source = ""
        # Transcript echo guard reads this only from RAM; never log or persist it.
        self._last_spoken_text = ""
        self._last_spoken_at = 0.0
        self._spoken_text_lock = threading.Lock()
        self._last_cloud_source = ""
        self._voice_profile_lock = threading.RLock()
        self._voice_style_hint = ""
        self._voice_bilingual = False
        self._voice_salutation = "cô"
        self._offline_pitch = 1.0  # giữ API tương thích; không bóp pitch giọng nữa.
        self._offline_tempo = 1.0
        self._voice_profile_generation = 0
        if enabled and (os.getenv("ROBOT_EXPRESSIVE_TTS") == "1" or self._prefer_cloud):
            if not os.getenv("GEMINI_API_KEY"):
                _load_dotenv()
            self._cloud_key = os.getenv("GEMINI_API_KEY", "").strip()
        self._cloud_model = os.getenv("ROBOT_GEMINI_TTS_MODEL") or "gemini-3.8-flash-lite-tts"
        self._cloud_voice = os.getenv("ROBOT_GEMINI_TTS_VOICE") or "Sulafat"
        if not enabled:
            return

        for name, args in (("pw-play", ["-"]), ("paplay", []), ("aplay", ["-q"])):
            executable = shutil.which(name)
            if executable:
                self._players.append([executable, *args])

        edge_path = os.path.expanduser(os.getenv("ROBOT_EDGE_BIN", "").strip())
        self._edge = shutil.which(edge_path) if edge_path else None
        self._edge = self._edge or shutil.which("edge-tts")
        if not self._edge:
            bundled_edge = Path.home() / ".local" / "bin" / "edge-tts"
            if bundled_edge.is_file():
                self._edge = str(bundled_edge)
        self._edge_player = shutil.which("ffplay")

        try:
            self._vieneu = VieNeuClient()
        except Exception as error:
            print(f"TTS VieNeu chưa sẵn sàng: {type(error).__name__}")
            self._vieneu = None

        espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        if espeak:
            self._engines.append(("eSpeak", [espeak, "-v", "vi", "-s", "125", "--stdout", "--stdin"], None))

        has_local_voice = bool(self._engines or getattr(self._vieneu, "available", False))
        has_cloud_voice = bool(self._cloud_key and self._players)
        has_edge_voice = bool(self._edge and self._edge_player)
        self._ready = bool((has_local_voice or has_cloud_voice or has_edge_voice)
                           and (winsound is not None or self._players or has_edge_voice))
        if self._ready:
            if getattr(self._vieneu, "available", False):
                print("TTS offline: VieNeu-TTS v3nano (giọng Việt tự nhiên).")
            elif self._engines:
                print(f"TTS offline dự phòng: {self._engines[0][0]}.")
            if self._edge and self._edge_player:
                print("TTS Edge Neural sẵn sàng làm giọng dự phòng khi được phép dùng mạng.")
            if self._cloud_key:
                print("Giọng Gemini đã bật cho lời nhắc, bài học và trò chơi.")
            threading.Thread(target=self._run, daemon=True).start()
        else:
            print("TTS offline chưa sẵn sàng. Cần bộ đọc và pw-play, paplay hoặc aplay.")

    def is_idle(self):
        return self._queue.unfinished_tasks == 0

    @property
    def last_spoken_text(self):
        """Recent TTS text for echo filtering; expire it so later child speech is not suppressed."""
        lock = getattr(self, "_spoken_text_lock", None)
        if lock is None:
            return ""
        with lock:
            if monotonic() - getattr(self, "_last_spoken_at", 0.0) > 5.0:
                return ""
            return getattr(self, "_last_spoken_text", "")

    def _remember_spoken_text(self, text):
        lock = getattr(self, "_spoken_text_lock", None)
        if lock is None:
            lock = self._spoken_text_lock = threading.Lock()
        with lock:
            self._last_spoken_text = text[:1200] if isinstance(text, str) else ""
            self._last_spoken_at = monotonic()

    def say(self, text, *, allow_edge=False, allow_cloud=False, remember=True):
        if not isinstance(text, str) or not text.strip():
            return False
        if not self._ready or self._stop.is_set():
            return False
        with getattr(self, "_voice_profile_lock", threading.RLock()):
            salutation = getattr(self, "_voice_salutation", "cô")
        text = adapt_salutation(text, salutation)
        try:
            with self._repeat_lock:
                generation = self._repeat_generation if remember else -1
                self._queue.put_nowait((text, allow_edge, allow_cloud, generation))
            self._remember_spoken_text(text)
        except queue.Full:
            return False
        return True

    def set_voice_profile(self, voice: str, style_hint: str = "", bilingual: bool = False,
                          salutation: str = "cô", vieneu_voice: str = "",
                          vieneu_speed: float = 1.0, offline_pitch=None, offline_tempo=None):
        """Đổi giọng/phong cách đọc an toàn giữa các luồng và vô hiệu cache giọng cũ."""
        voice = voice.strip() if isinstance(voice, str) else ""
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", voice):
            voice = os.getenv("ROBOT_GEMINI_TTS_VOICE", "Sulafat").strip() or "Sulafat"
        style_hint = style_hint if isinstance(style_hint, str) else ""
        style_hint = " ".join(style_hint.split())[:400]
        bilingual = bilingual is True
        salutation = salutation.strip().casefold() if isinstance(salutation, str) else "cô"
        if salutation not in {"cô", "thầy"}:
            salutation = "cô"
        vieneu_voice = vieneu_voice.strip() if isinstance(vieneu_voice, str) else ""
        if not vieneu_voice or len(vieneu_voice) > 60:
            vieneu_voice = DEFAULT_VIENEU_VOICE
        try:
            vieneu_speed = float(vieneu_speed)
        except (TypeError, ValueError):
            vieneu_speed = 1.0
        if not math.isfinite(vieneu_speed) or not 0.75 <= vieneu_speed <= 1.35:
            vieneu_speed = 1.0
        # Deprecated shaping values remain accepted for old callers, but are
        # intentionally not used: teacher profiles now select real voices.
        try:
            offline_pitch = float(offline_pitch)
            offline_tempo = float(offline_tempo)
        except (TypeError, ValueError):
            offline_pitch, offline_tempo = 1.0, 1.0
        if offline_pitch is None or not math.isfinite(offline_pitch) or not 0.40 <= offline_pitch <= 1.5:
            offline_pitch = 1.0
        if offline_tempo is None or not math.isfinite(offline_tempo) or not 0.75 <= offline_tempo <= 1.3:
            offline_tempo = 1.0

        lock = getattr(self, "_voice_profile_lock", None)
        if lock is None:  # Hỗ trợ các test/adapter dựng object không qua __init__.
            lock = self._voice_profile_lock = threading.RLock()
        with lock:
            current_style = getattr(self, "_voice_style_hint", "")
            current_bilingual = getattr(self, "_voice_bilingual", False)
            current_salutation = getattr(self, "_voice_salutation", "cô")
            current_pitch = getattr(self, "_offline_pitch", 1.0)
            current_tempo = getattr(self, "_offline_tempo", 1.0)
            current_vieneu_voice = getattr(self, "_vieneu_voice", DEFAULT_VIENEU_VOICE)
            current_vieneu_speed = getattr(self, "_vieneu_speed", 1.0)
            if (voice, style_hint, bilingual, salutation, vieneu_voice, vieneu_speed) == (
                    self._cloud_voice, current_style, current_bilingual, current_salutation,
                    current_vieneu_voice, current_vieneu_speed) and (
                    offline_pitch, offline_tempo) == (current_pitch, current_tempo):
                return False
            self._cloud_voice = voice
            self._voice_style_hint = style_hint
            self._voice_bilingual = bilingual
            self._voice_salutation = salutation
            self._offline_pitch = offline_pitch
            self._offline_tempo = offline_tempo
            self._vieneu_voice = vieneu_voice
            self._vieneu_speed = vieneu_speed
            self._voice_profile_generation = getattr(self, "_voice_profile_generation", 0) + 1
            self._cloud_cache.clear()
            getattr(self, "_cloud_cache_source", {}).clear()
        return True

    def clear_repeat(self):
        with self._repeat_lock:
            self._repeat_generation += 1
            self._last_repeatable = None

    def repeat_last(self):
        with self._repeat_lock:
            text = self._last_repeatable
        if not text:
            return False
        with getattr(self, "_voice_profile_lock", threading.RLock()):
            salutation = getattr(self, "_voice_salutation", "cô")
        cue = ("Để thầy đọc chậm lại cho con nghe rõ nha. " if salutation == "thầy"
               else REPEAT_CUE)
        return self.say(cue + text, allow_cloud=True, remember=False)

    def say_reminder(self, kind):
        """Giãn các lời nhắc tự động, kể cả khi chúng đến từ báo hiệu khác nhau."""
        now = monotonic()
        if not self._nudge_policy.decide(kind, now, commit=False).speaks():
            self._nudge_policy.decide(kind, now)
            return False
        phrases = REMINDERS[kind]
        count = self._reminder_counts.get(kind, 0)
        if self.say(phrases[count % len(phrases)], allow_edge=True, allow_cloud=True):
            self._nudge_policy.decide(kind, now)
            self._reminder_counts[kind] = count + 1
            return True
        return False

    def toggle_quiet_mode(self):
        self._nudge_policy.toggle_snooze(monotonic())

    def quiet_seconds_remaining(self):
        return ceil(self._nudge_policy.snooze_remaining(monotonic()))

    def observe_posture(self, is_good):
        return self._nudge_policy.on_posture_update(is_good, monotonic())

    def close(self):
        self._stop.set()
        vieneu = getattr(self, "_vieneu", None)
        if vieneu is not None:
            try:
                vieneu.close()
            except Exception:
                pass

    def _speak_edge(self, text):
        """Tổng hợp Edge Neural trong RAM; chỉ được gọi ở nhánh cho phép mạng."""
        edge = getattr(self, "_edge", None)
        player = getattr(self, "_edge_player", None)
        if not edge or not player:
            return False
        if getattr(self, "_stop", threading.Event()).is_set() or monotonic() < getattr(self, "_edge_retry_at", 0.0):
            return False
        with getattr(self, "_voice_profile_lock", threading.RLock()):
            salutation = getattr(self, "_voice_salutation", "cô")
            voice_name = getattr(self, "_cloud_voice", "Sulafat")
            vieneu_voice = getattr(self, "_vieneu_voice", DEFAULT_VIENEU_VOICE)
            vieneu_speed = getattr(self, "_vieneu_speed", 1.0)
        voice, rate, pitch = _edge_profile(voice_name, salutation, vieneu_voice, vieneu_speed)
        try:
            audio = subprocess.run(
                [edge, "--voice", voice, f"--rate={rate}", f"--pitch={pitch}",
                 "--text", text, "--write-media", "-", "--no-progress"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                check=True, timeout=22,
            ).stdout
            if not audio:
                raise ValueError("Edge TTS không trả âm thanh")
            if self._stop.is_set():
                return False
            subprocess.run(
                [player, "-nodisp", "-autoexit", "-loglevel", "error", "-i", "pipe:0"],
                input=audio, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=True, timeout=75,
            )
            self.last_spoken_source = f"Edge TTS · {voice}"
            return True
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            self._edge_retry_at = monotonic() + EDGE_RETRY_SECONDS
            print(f"TTS Edge chưa phát được; thử giọng dự phòng ({type(error).__name__}).")
            return False

    def _speak_vieneu(self, text):
        client = getattr(self, "_vieneu", None)
        if client is None or not getattr(client, "available", False):
            return False
        try:
            audio, voice = self._synthesize_vieneu(text)
        except Exception as error:
            print(f"TTS VieNeu chưa đọc được; dùng giọng dự phòng ({type(error).__name__}).")
            return False
        if self._play_wav(audio):
            self.last_spoken_source = f"VieNeu v3nano · {voice}"
            return True
        return False

    def _vieneu_settings(self, text):
        with getattr(self, "_voice_profile_lock", threading.RLock()):
            voice = getattr(self, "_vieneu_voice", DEFAULT_VIENEU_VOICE)
            speed = getattr(self, "_vieneu_speed", 1.0)
        if text.startswith(REPEAT_CUE) or text.startswith("Để thầy đọc chậm lại"):
            speed = max(0.75, speed * 0.88)
        return voice, speed

    def _synthesize_vieneu(self, text, *, voice=None, speed=None):
        client = getattr(self, "_vieneu", None)
        if client is None or not getattr(client, "available", False):
            return None, ""
        if voice is None or speed is None:
            voice, speed = self._vieneu_settings(text)
        audio = client.synthesize(text, voice=voice, speed=speed)
        if not audio or not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
            return None, voice
        return audio, voice

    def _speak_vieneu_pipelined(self, text):
        """Start playback after sentence one while one worker synthesizes the next sentence."""
        sentences = _split_speech_sentences(text)
        client = getattr(self, "_vieneu", None)
        if len(sentences) < 2 or client is None or not getattr(client, "available", False):
            return None
        voice, speed = self._vieneu_settings(text)
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="vieneu-sentence") as pool:
                pending = pool.submit(self._synthesize_vieneu, sentences[0], voice=voice, speed=speed)
                first_audio, selected_voice = pending.result()
                if first_audio is None:
                    return None
                # Queue the next render before blocking on playback of sentence one.
                pending = pool.submit(self._synthesize_vieneu, sentences[1], voice=voice, speed=speed)
                if self._stop.is_set():
                    return False
                if not self._play_wav(first_audio):
                    return None
                self.last_spoken_source = f"VieNeu v3nano · {selected_voice}"
                self._remember_spoken_text(sentences[0])

                for index in range(1, len(sentences)):
                    if self._stop.is_set():
                        return False
                    audio, selected_voice = pending.result()
                    if audio is None:
                        # Preserve the remaining text even if one streamed synthesis fails.
                        remaining = " ".join(sentences[index:])
                        played = self._speak(remaining, allow_cloud=False)
                        self._remember_spoken_text(text)
                        return played
                    if index + 1 < len(sentences):
                        pending = pool.submit(
                            self._synthesize_vieneu, sentences[index + 1],
                            voice=voice, speed=speed,
                        )
                    if not self._play_wav(audio):
                        self._remember_spoken_text(text)
                        return False
                    self.last_spoken_source = f"VieNeu v3nano · {selected_voice}"
                    self._remember_spoken_text(sentences[index])
            self._remember_spoken_text(text)
            return True
        except Exception as error:
            print(f"TTS VieNeu pipeline chưa đọc được ({type(error).__name__}).")
            self._remember_spoken_text(text)
            return None

    def _cloud_audio(self, text):
        if not self._cloud_key or self._stop.is_set():
            return None
        cacheable = len(text) <= 160 and text in CACHEABLE_CLOUD_TEXTS
        lock = getattr(self, "_voice_profile_lock", None)
        if lock is None:  # Tương thích với fixture test tối giản.
            lock = self._voice_profile_lock = threading.RLock()
            self._voice_style_hint = getattr(self, "_voice_style_hint", "")
            self._voice_bilingual = getattr(self, "_voice_bilingual", False)
            self._voice_salutation = getattr(self, "_voice_salutation", "cô")
            self._offline_pitch = getattr(self, "_offline_pitch", 1.0)
            self._offline_tempo = getattr(self, "_offline_tempo", 1.0)
            self._voice_profile_generation = getattr(self, "_voice_profile_generation", 0)
        if not hasattr(self, "_cloud_model_retry_at"):
            self._cloud_model_retry_at = {}
        if not hasattr(self, "_cloud_cache_source"):
            self._cloud_cache_source = {}
        with lock:
            voice = self._cloud_voice
            style_hint = getattr(self, "_voice_style_hint", "")
            bilingual = getattr(self, "_voice_bilingual", False)
            profile_generation = self._voice_profile_generation
            cache_key = (voice, text)
            if cacheable and cache_key in self._cloud_cache:
                self._last_cloud_source = getattr(self, "_cloud_cache_source", {}).get(
                    cache_key, f"Gemini {self._cloud_model} · {voice}"
                )
                return self._cloud_cache[cache_key]
        if monotonic() < self._cloud_retry_at:
            return None
        now = monotonic()
        configured_model = getattr(self, "_cloud_model", "")
        models = tuple(dict.fromkeys(
            ([configured_model] if configured_model else []) + list(CLOUD_TTS_MODELS)
        ))
        last_error = None
        for model in models:
            if now < getattr(self, "_cloud_model_retry_at", {}).get(model, 0.0):
                continue
            try:
                if model.startswith("gemini-3.8-"):
                    audio = self._request_interactions_tts(model, text, voice, style_hint, bilingual)
                else:
                    audio = self._request_generate_content_tts(model, text, voice)
            except requests.HTTPError as error:
                status = getattr(getattr(error, "response", None), "status_code", None)
                last_error = error
                if status in {404, 429}:
                    self._cloud_model_retry_at[model] = monotonic() + 60.0
                    continue
                if status is not None and status >= 500:
                    self._cloud_model_retry_at[model] = monotonic() + 60.0
                    continue
                self._cloud_retry_at = monotonic() + 60.0
                print(f"Gemini TTS báo lỗi HTTP {status}; cô dùng giọng offline.")
                return None
            except requests.RequestException as error:
                self._cloud_retry_at = monotonic() + 60.0
                print(f"Gemini TTS mất kết nối; cô dùng giọng offline ({type(error).__name__}).")
                return None
            except (KeyError, IndexError, TypeError, ValueError, StopIteration, AttributeError) as error:
                last_error = error
                self._cloud_model_retry_at[model] = monotonic() + 60.0
                continue

            with lock:
                # Nếu giáo viên đổi giữa lúc request bay, bỏ audio của profile cũ.
                if profile_generation != self._voice_profile_generation:
                    return None
                self._last_cloud_source = f"Gemini {model} · {voice}"
                if cacheable:
                    if len(self._cloud_cache) >= 32:
                        oldest = next(iter(self._cloud_cache))
                        self._cloud_cache.pop(oldest, None)
                        self._cloud_cache_source.pop(oldest, None)
                    self._cloud_cache[cache_key] = audio
                    self._cloud_cache_source[cache_key] = self._last_cloud_source
            return audio

        if last_error is not None:
            self._cloud_retry_at = monotonic() + 60.0
            print(f"Gemini TTS tạm hết lượt hoặc lỗi; cô chuyển giọng offline ({type(last_error).__name__}).")
        return None

    def _request_interactions_tts(self, model, text, voice, style_hint, bilingual):
        styles = [style_hint.strip()[:180]] if style_hint.strip() else []
        if bilingual:
            styles.append("Natural Vietnamese-English bilingual pronunciation, clear English words")
        if text.startswith(REPEAT_CUE) or text.startswith("Để thầy đọc chậm lại"):
            styles.append("slowly, with clear pauses")
        annotations = [{"type": "speech_metadata", "style": "; ".join(styles)}] if styles else []
        content = {"type": "text", "text": text}
        if annotations:
            content["annotations"] = annotations
        response = requests.post(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            headers={"x-goog-api-key": self._cloud_key},
            json={
                "model": model,
                "input": [{"type": "user_input", "content": [content]}],
                "response_format": {"type": "audio"},
                "generation_config": {"speech_config": [{"voice": voice}]},
            },
            timeout=12,
        )
        response.raise_for_status()
        payload = response.json()
        audio_parts = [
            part for step in payload.get("steps", []) if step.get("type") == "model_output"
            for part in step.get("content", []) if part.get("type") == "audio" and part.get("data")
        ]
        if not audio_parts:
            raise ValueError("Gemini Interactions không trả audio")
        inline = audio_parts[-1]
        audio = base64.b64decode(inline["data"], validate=True)
        mime_type = str(inline.get("mime_type", inline.get("mimeType", "audio/wav"))).lower()
        if mime_type.startswith("audio/l16") and not audio.startswith(b"RIFF"):
            audio = self._wrap_pcm(audio, 24000)
        if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
            raise ValueError("Dữ liệu Gemini TTS không phải WAV")
        return audio

    def _request_generate_content_tts(self, model, text, voice):
        response = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": self._cloud_key},
            json={
                "contents": [{"parts": [{"text": text}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
                },
            },
            timeout=12,
        )
        response.raise_for_status()
        candidate = response.json()["candidates"][0]
        if candidate.get("finishReason", "STOP") != "STOP":
            raise ValueError("Phản hồi giọng đọc chưa hoàn chỉnh")
        parts = candidate["content"]["parts"]
        inline = next(part["inlineData"] for part in parts if "inlineData" in part)
        audio = base64.b64decode(inline["data"], validate=True)
        if inline["mimeType"].lower().startswith("audio/l16") and not audio.startswith(b"RIFF"):
            audio = self._wrap_pcm(audio, 24000)
        if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
            raise ValueError("Dữ liệu Gemini TTS không phải WAV")
        return audio

    @staticmethod
    def _wrap_pcm(audio, sample_rate):
        if not audio or len(audio) % 2:
            raise ValueError("PCM không hợp lệ")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
            wav.writeframes(audio)
        return buffer.getvalue()

    def _speak(self, text, *, allow_edge=False, allow_cloud=False):
        # Keep the exact utterance currently being played in RAM so the mic can
        # discard a transcription of the robot's own speaker output.
        self._remember_spoken_text(text)
        prefer_cloud = getattr(self, "_prefer_cloud", False)
        if allow_cloud and prefer_cloud:
            audio = self._cloud_audio(text)
            if audio and self._play_wav(audio):
                self.last_spoken_source = getattr(self, "_last_cloud_source", "Gemini TTS")
                return True
        if self._speak_vieneu(text):
            return True
        if allow_cloud and not prefer_cloud:
            audio = self._cloud_audio(text)
            if audio and self._play_wav(audio):
                self.last_spoken_source = getattr(self, "_last_cloud_source", "Gemini TTS")
                return True
        # Edge sends text over the network, so treat it as cloud and honor G5.
        if allow_cloud and self._speak_edge(text):
            return True
        for name, engine, sample_rate in self._engines:
            if self._stop.is_set():
                return
            try:
                audio = subprocess.run(
                    engine, input=(text + "\n").encode("utf-8"),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                    check=True, timeout=15,
                ).stdout
                if sample_rate is not None:
                    audio = self._wrap_pcm(audio, sample_rate)
                if not audio.startswith(b"RIFF"):
                    raise ValueError("không nhận được WAV")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                print(f"TTS {name} lỗi: {error}")
                continue

            if self._play_wav(audio):
                self.last_spoken_source = f"{name} offline"
                return True
            return False
        return False

    def _play_wav(self, audio):
        if winsound is not None and not self._stop.is_set():
            try:
                winsound.PlaySound(audio, winsound.SND_MEMORY)
                return True
            except RuntimeError as error:
                print(f"TTS trình phát Windows lỗi: {error}")

        if monotonic() < getattr(self, "_player_retry_at", 0.0):
            return False

        try:
            with wave.open(io.BytesIO(audio), "rb") as wav:
                duration = wav.getnframes() / max(1, wav.getframerate())
            play_timeout = max(30, ceil(duration) + 15)
        except (OSError, EOFError, wave.Error, ZeroDivisionError):
            play_timeout = 30

        for player in self._players:
            if self._stop.is_set():
                return False
            try:
                subprocess.run(player, input=audio, check=True, timeout=play_timeout,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except subprocess.TimeoutExpired:
                print(f"TTS trình phát {Path(player[0]).name} quá thời lượng chờ ({play_timeout}s).")
                # A timed-out player may already have emitted the audio. Do not replay
                # the same WAV through another backend, and avoid blocking on it again.
                self._player_retry_at = monotonic() + PLAYER_RETRY_SECONDS
                return False
            except (OSError, subprocess.SubprocessError) as error:
                print(f"TTS trình phát {Path(player[0]).name} lỗi: {error}")
        return False

    def _run(self):
        while not self._stop.is_set():
            try:
                text, allow_edge, allow_cloud, generation = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                pipelined = None
                if not getattr(self, "_prefer_cloud", False):
                    pipelined = self._speak_vieneu_pipelined(text)
                played = (self._speak(text, allow_edge=allow_edge, allow_cloud=allow_cloud)
                          if pipelined is None else pipelined)
                if played and allow_cloud:
                    with self._repeat_lock:
                        if generation == self._repeat_generation:
                            self._last_repeatable = text
            finally:
                self._queue.task_done()
