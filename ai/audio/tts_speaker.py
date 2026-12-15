"""Phát lời nhắc tiếng Việt offline, tuần tự trên một worker."""

import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading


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
            self._engines.append(("Piper", [piper, "-m", str(model), "-f", "-"]))
        elif model_path:
            print("TTS Piper chưa sẵn sàng. Kiểm tra ROBOT_PIPER_BIN và ROBOT_PIPER_MODEL.")

        espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        if espeak:
            self._engines.append(("eSpeak", [espeak, "-v", "vi", "-s", "145", "--stdout", "--stdin"]))

        if self._engines and self._players:
            print(f"TTS offline: {self._engines[0][0]} tiếng Việt.")
            threading.Thread(target=self._run, daemon=True).start()
        else:
            print("TTS offline chưa sẵn sàng. Cần bộ đọc và pw-play, paplay hoặc aplay.")

    def say(self, text):
        if not self._engines or not self._players or self._stop.is_set():
            return
        try:
            self._queue.put_nowait(text)
        except queue.Full:
            pass  # Bỏ lời nhắc mới nếu loa chưa phát kịp.

    def close(self):
        self._stop.set()

    def _speak(self, text):
        for name, engine in self._engines:
            if self._stop.is_set():
                return
            try:
                audio = subprocess.run(
                    engine, input=(text + "\n").encode("utf-8"),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    check=True, timeout=15,
                ).stdout
                if not audio.startswith(b"RIFF"):
                    raise ValueError("không nhận được WAV")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                print(f"TTS {name} lỗi: {error}")
                continue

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
