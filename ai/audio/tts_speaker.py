"""Phát lời nhắc tiếng Việt offline, tuần tự trên một worker."""
import queue
import shutil
import subprocess
import threading


class VietnameseSpeaker:
    def __init__(self, enabled=True):
        self._engine = (shutil.which("espeak-ng") or shutil.which("espeak")) if enabled else None
        self._queue = queue.Queue(maxsize=4)
        self._stop = threading.Event()
        if self._engine:
            threading.Thread(target=self._run, daemon=True).start()
        elif enabled:
            print("TTS offline chưa sẵn sàng. Cài espeak-ng hoặc espeak để phát lời nhắc.")

    def say(self, text):
        if not self._engine or self._stop.is_set():
            return
        try:
            self._queue.put_nowait(text)
        except queue.Full:
            pass  # Bỏ lời nhắc mới nếu loa chưa phát kịp.

    def close(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                text = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if self._stop.is_set():
                break
            try:
                subprocess.run(
                    [self._engine, "-v", "vi", "-s", "145", "--stdin"],
                    input=text, text=True, check=True, timeout=12,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except (OSError, subprocess.SubprocessError) as error:
                print(f"TTS offline lỗi: {error}")
