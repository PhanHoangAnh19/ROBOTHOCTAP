"""Phát lời nhắc tiếng Việt offline, tuần tự trên một worker."""

import base64
import io
import json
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
    from ai.feedback.care_policy import BREAK_TEXTS, GREETING_TEXTS, WATER_TEXTS
    from ai.feedback.nudge_policy import NudgePolicy
    from ai.utils.runtime_settings import env_threshold
else:
    from clients.llm_client import _load_dotenv
    from feedback.care_policy import BREAK_TEXTS, GREETING_TEXTS, WATER_TEXTS
    from feedback.nudge_policy import NudgePolicy
    from utils.runtime_settings import env_threshold

try:
    import winsound
except ImportError:
    winsound = None


REMINDER_GAP_SECONDS = 180.0
EDGE_RETRY_SECONDS = 45.0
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


ROUTINE_TEXTS = {text for phrases in REMINDERS.values() for text in phrases}
CACHEABLE_CLOUD_TEXTS = ROUTINE_TEXTS | set(BREAK_TEXTS + GREETING_TEXTS + WATER_TEXTS)
MAX_SPOKEN_ANSWER = 260
REPEAT_CUE = "Để cô đọc chậm lại cho con nghe rõ nha. "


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
        self._engines = []
        self._edge = None
        self._edge_player = None
        self._edge_cache = {}
        self._edge_retry_at = 0.0
        self._ready = False
        self._cloud_key = ""
        self._cloud_retry_at = 0.0
        self._cloud_cache = {}
        if enabled and os.getenv("ROBOT_EXPRESSIVE_TTS") == "1":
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

        edge_path = os.getenv("ROBOT_EDGE_BIN")
        if edge_path and Path("/dev/stdout").exists():
            self._edge = shutil.which(os.path.expanduser(edge_path))
            self._edge_player = shutil.which("ffplay")

        piper = shutil.which(os.path.expanduser(os.getenv("ROBOT_PIPER_BIN", "piper")))
        model_path = os.getenv("ROBOT_PIPER_MODEL")
        model = Path(model_path).expanduser() if model_path else None
        if piper and model and model.is_file():
            try:
                config = json.loads(Path(f"{model}.json").read_text(encoding="utf-8"))
                sample_rate = int(config["audio"]["sample_rate"])
                if sample_rate <= 0:
                    raise ValueError("sample_rate phải lớn hơn 0")
                length_scale = env_threshold("ROBOT_PIPER_LENGTH_SCALE", 1.32, 0.9, 1.7)
                sentence_pause = env_threshold("ROBOT_PIPER_SENTENCE_PAUSE", 0.42, 0.0, 1.0)
                self._engines.append(("Piper", [
                    piper, "-m", str(model), "--length-scale", str(length_scale),
                    "--noise-scale", "0.72", "--sentence-silence", str(sentence_pause), "--output-raw",
                ], sample_rate))
            except (OSError, KeyError, TypeError, ValueError) as error:
                print(f"TTS Piper không đọc được cấu hình model: {error}")
        elif model_path:
            print("TTS Piper chưa sẵn sàng. Kiểm tra ROBOT_PIPER_BIN và ROBOT_PIPER_MODEL.")

        espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        if espeak:
            self._engines.append(("eSpeak", [espeak, "-v", "vi", "-s", "125", "--stdout", "--stdin"], None))

        self._ready = bool(self._engines and (winsound is not None or self._players))
        if self._ready:
            print(f"TTS offline: {self._engines[0][0]} tiếng Việt.")
            if self._cloud_key:
                print("Giọng Gemini đã bật cho lời nhắc, bài học và trò chơi.")
            threading.Thread(target=self._run, daemon=True).start()
        else:
            print("TTS offline chưa sẵn sàng. Cần bộ đọc và pw-play, paplay hoặc aplay.")

    def is_idle(self):
        return self._queue.unfinished_tasks == 0

    def say(self, text, *, allow_edge=False, allow_cloud=False, remember=True):
        if not isinstance(text, str) or not text.strip():
            return False
        if not self._ready or self._stop.is_set():
            return False
        try:
            with self._repeat_lock:
                generation = self._repeat_generation if remember else -1
                self._queue.put_nowait((text, allow_edge, allow_cloud, generation))
        except queue.Full:
            return False
        return True

    def clear_repeat(self):
        with self._repeat_lock:
            self._repeat_generation += 1
            self._last_repeatable = None

    def repeat_last(self):
        with self._repeat_lock:
            text = self._last_repeatable
        return self.say(REPEAT_CUE + text, allow_cloud=True, remember=False) if text else False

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

    def _play_edge_reminder(self, text):
        if not self._edge or not self._edge_player or text not in ROUTINE_TEXTS:
            return False
        if self._stop.is_set() or monotonic() < self._edge_retry_at:
            return False
        try:
            audio = self._edge_cache.get(text)
            if audio is None:
                audio = subprocess.run(
                    [self._edge, "--voice", "vi-VN-HoaiMyNeural", "--rate=-18%",
                     "--text", text, "--write-media", "/dev/stdout"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    check=True, timeout=5,
                ).stdout
                if not audio:
                    raise ValueError("Edge TTS không trả âm thanh")
                self._edge_cache[text] = audio
            if self._stop.is_set():
                return False
            subprocess.run(
                [self._edge_player, "-nodisp", "-autoexit", "-loglevel", "error", "-i", "pipe:0"],
                input=audio, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=True, timeout=15,
            )
            return True
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            self._edge_retry_at = monotonic() + EDGE_RETRY_SECONDS
            print(f"TTS Edge chưa phát được, dùng giọng offline: {error}")
            return False

    def _cloud_audio(self, text):
        if not self._cloud_key or self._stop.is_set():
            return None
        cacheable = len(text) <= 160 and text in CACHEABLE_CLOUD_TEXTS
        if cacheable and text in self._cloud_cache:
            return self._cloud_cache[text]
        if monotonic() < self._cloud_retry_at:
            return None
        pace = "Lần này đọc chậm hơn nữa và ngắt rõ giữa các ý. " if text.startswith(REPEAT_CUE) else ""
        prompt = (
            "Đọc bằng giọng cô giáo tiểu học Việt Nam dịu dàng, dễ thương, chậm rãi "
            "và rõ từng tiếng. Mỉm cười và nhấn nhẹ khi khen, hạ giọng ấm khi hỏi han. "
            "Ngắt tự nhiên sau dấu phẩy và nghỉ rõ sau mỗi câu để bé nghe kịp. "
            + pace + "Chỉ đọc nguyên văn đoạn sau, không đọc lời hướng dẫn:\n" + text
        )
        try:
            response = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self._cloud_model}:generateContent",
                headers={"x-goog-api-key": self._cloud_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self._cloud_voice}}},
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
                raise ValueError("Dữ liệu giọng đọc không phải WAV")
        except (requests.RequestException, KeyError, IndexError, TypeError, ValueError, StopIteration):
            self._cloud_retry_at = monotonic() + 60.0
            print("Giọng Gemini tạm gián đoạn. Cô dùng giọng offline.")
            return None

        if cacheable:
            if len(self._cloud_cache) >= 32:
                self._cloud_cache.pop(next(iter(self._cloud_cache)))
            self._cloud_cache[text] = audio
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
        if allow_cloud:
            audio = self._cloud_audio(text)
            if audio and self._play_wav(audio):
                return True
        if allow_edge and not self._cloud_key and self._play_edge_reminder(text):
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

            return self._play_wav(audio)
        return False

    def _play_wav(self, audio):
        if winsound is not None and not self._stop.is_set():
            try:
                winsound.PlaySound(audio, winsound.SND_MEMORY)
                return True
            except RuntimeError as error:
                print(f"TTS trình phát Windows lỗi: {error}")

        for player in self._players:
            if self._stop.is_set():
                return False
            try:
                subprocess.run(player, input=audio, check=True, timeout=30,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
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
                played = self._speak(text, allow_edge=allow_edge, allow_cloud=allow_cloud)
                if played and allow_cloud:
                    with self._repeat_lock:
                        if generation == self._repeat_generation:
                            self._last_repeatable = text
            finally:
                self._queue.task_done()
