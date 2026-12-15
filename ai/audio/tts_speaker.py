"""Phát lời nhắc tiếng Việt offline, tuần tự trên một worker."""

import io
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import wave

try:
    import winsound
except ImportError:
    winsound = None


class VietnameseSpeaker:
    def __init__(self, enabled=True):
        self._queue = queue.Queue(maxsize=4)
        self._stop = threading.Event()
        self._players = []
        self._engines = []
        if not enabled:
            return

        for name, args in (("pw-play", ["-"]), ("paplay", []), ("aplay", ["-q"])):
            executable = shutil.which(name)
            if executable:
                self._players.append([executable, *args])

        piper = shutil.which(os.getenv("ROBOT_PIPER_BIN", "piper"))
        model_path = os.getenv("ROBOT_PIPER_MODEL")
        model = Path(model_path).expanduser() if model_path else None
        if piper and model and model.is_file():
            try:
                config = json.loads(Path(f"{model}.json").read_text(encoding="utf-8"))
                sample_rate = int(config["audio"]["sample_rate"])
                if sample_rate <= 0:
                    raise ValueError("sample_rate phải lớn hơn 0")
                self._engines.append(("Piper", [piper, "-m", str(model), "--output-raw"], sample_rate))
            except (OSError, KeyError, TypeError, ValueError) as error:
                print(f"TTS Piper không đọc được cấu hình model: {error}")
        elif model_path:
            print("TTS Piper chưa sẵn sàng. Kiểm tra ROBOT_PIPER_BIN và ROBOT_PIPER_MODEL.")

        espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        if espeak:
            self._engines.append(("eSpeak", [espeak, "-v", "vi", "-s", "145", "--stdout", "--stdin"], None))

        if self._engines and (winsound is not None or self._players):
            print(f"TTS offline: {self._engines[0][0]} tiếng Việt.")
            threading.Thread(target=self._run, daemon=True).start()
        else:
            print("TTS offline chưa sẵn sàng. Cần bộ đọc và pw-play, paplay hoặc aplay.")

    def say(self, text):
        if not self._engines or (winsound is None and not self._players) or self._stop.is_set():
            return
        try:
            self._queue.put_nowait(text)
        except queue.Full:
            pass  # Bỏ lời nhắc mới nếu loa chưa phát kịp.

    def close(self):
        self._stop.set()

    def _speak(self, text):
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
                    subprocess.run(player, input=audio, check=True, timeout=15,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
                except (OSError, subprocess.SubprocessError) as error:
                    print(f"TTS trình phát {Path(player[0]).name} lỗi: {error}")
            return  # Thử hết trình phát rồi; đổi bộ đọc không khắc phục lỗi loa.

    def _run(self):
        while not self._stop.is_set():
            try:
                text = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            self._speak(text)
