"""Phát lời nhắc tiếng Việt offline, tuần tự trên một worker."""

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

if __package__ == "ai.audio":
    from ai.feedback.nudge_policy import NudgePolicy
    from ai.utils.runtime_settings import env_threshold
else:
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
        "Mình ngồi thẳng lên một chút nhé.",
        "Con thả lỏng vai rồi nâng cằm nhẹ nhé.",
    ),
    "drowsy": (
        "Mệt rồi thì mình nghỉ một chút nhé.",
        "Con có muốn nghỉ mắt một lát không?",
    ),
    "away": (
        "Mình quay lại chỗ đang làm dở nhé.",
        "Khi sẵn sàng, mình học tiếp nhé.",
    ),
    "no_face": (
        "Con nhìn về phía camera một chút nhé.",
        "Con dịch vào khung một chút nhé.",
    ),
}


ROUTINE_TEXTS = {text for phrases in REMINDERS.values() for text in phrases}
MAX_SPOKEN_ANSWER = 350


def speech_text(answer):
    """Giữ chữ và ký hiệu toán, bỏ định dạng màn hình và emoji."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", answer)
    text = "".join(ch for ch in text
                   if ch not in "*`#$\ufe0f\u200d" and unicodedata.category(ch) not in ("So", "Sk"))
    text = " ".join(text.split())
    if len(text) > MAX_SPOKEN_ANSWER:
        text = text[:MAX_SPOKEN_ANSWER + 1].rsplit(" ", 1)[0][:MAX_SPOKEN_ANSWER].rstrip(" ,;:") + "."
    return text


class VietnameseSpeaker:
    def __init__(self, enabled=True):
        self._queue = queue.Queue(maxsize=4)
        self._stop = threading.Event()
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
                self._engines.append(("Piper", [piper, "-m", str(model), "--length-scale", "1.08", "--noise-scale", "0.72", "--output-raw"], sample_rate))
            except (OSError, KeyError, TypeError, ValueError) as error:
                print(f"TTS Piper không đọc được cấu hình model: {error}")
        elif model_path:
            print("TTS Piper chưa sẵn sàng. Kiểm tra ROBOT_PIPER_BIN và ROBOT_PIPER_MODEL.")

        espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        if espeak:
            self._engines.append(("eSpeak", [espeak, "-v", "vi", "-s", "145", "--stdout", "--stdin"], None))

        self._ready = bool(self._engines and (winsound is not None or self._players))
        if self._ready:
            print(f"TTS offline: {self._engines[0][0]} tiếng Việt.")
            threading.Thread(target=self._run, daemon=True).start()
        else:
            print("TTS offline chưa sẵn sàng. Cần bộ đọc và pw-play, paplay hoặc aplay.")

    def is_idle(self):
        return self._queue.unfinished_tasks == 0

    def say(self, text, *, allow_edge=False):
        if not isinstance(text, str) or not text.strip():
            return False
        if not self._ready or self._stop.is_set():
            return False
        try:
            self._queue.put_nowait((text, allow_edge))
        except queue.Full:
            return False
        return True

    def say_reminder(self, kind):
        """Giãn các lời nhắc tự động, kể cả khi chúng đến từ báo hiệu khác nhau."""
        now = monotonic()
        if not self._nudge_policy.decide(kind, now, commit=False).speaks():
            self._nudge_policy.decide(kind, now)
            return False
        phrases = REMINDERS[kind]
        count = self._reminder_counts.get(kind, 0)
        if self.say(phrases[count % len(phrases)], allow_edge=True):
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
                    [self._edge, "--voice", "vi-VN-HoaiMyNeural", "--rate=-8%",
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

    def _speak(self, text, *, allow_edge=False):
        if allow_edge and self._play_edge_reminder(text):
            return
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
                    if not audio or len(audio) % 2:
                        raise ValueError("Piper không trả PCM hợp lệ")
                    buffer = io.BytesIO()
                    with wave.open(buffer, "wb") as wav:
                        wav.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
                        wav.writeframes(audio)
                    audio = buffer.getvalue()
                if not audio.startswith(b"RIFF"):
                    raise ValueError("không nhận được WAV")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                print(f"TTS {name} lỗi: {error}")
                continue

            if winsound is not None and not self._stop.is_set():
                try:
                    winsound.PlaySound(audio, winsound.SND_MEMORY)
                    return
                except RuntimeError as error:
                    print(f"TTS trình phát Windows lỗi: {error}")

            for player in self._players:
                if self._stop.is_set():
                    return
                try:
                    subprocess.run(player, input=audio, check=True, timeout=30,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
                except (OSError, subprocess.SubprocessError) as error:
                    print(f"TTS trình phát {Path(player[0]).name} lỗi: {error}")
            return  # Thử hết trình phát rồi; đổi bộ đọc không khắc phục lỗi loa.

    def _run(self):
        while not self._stop.is_set():
            try:
                text, allow_edge = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                self._speak(text, allow_edge=allow_edge)
            finally:
                self._queue.task_done()
