"""Worker bền vững cho VieNeu-TTS (ONNX CPU, 6 giọng Nam/Nữ Tiếng Việt thật).

Chạy trong tiến trình nền đọc JSON-line từ stdin và trả về JSON chứa WAV base64
trên stdout — hoàn toàn trong RAM (0 byte ghi ra đĩa, giữ chuẩn riêng tư G1/G5).
"""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import wave


DEFAULT_VIENEU_MODE = "v3nano"
DEFAULT_VIENEU_VOICE = "Trúc Ly"
STARTUP_TIMEOUT_SECONDS = 45.0
SYNTH_TIMEOUT_SECONDS = 30.0


def find_vieneu_python() -> str | None:
    """Tìm trình thông dịch Python có cài gói `vieneu`."""
    configured = os.getenv("ROBOT_VIENEU_PYTHON", "").strip()
    if configured:
        expanded = Path(configured).expanduser()
        if expanded.is_file():
            return str(expanded)
        found = shutil.which(configured)
        if found:
            return found

    if importlib.util.find_spec("vieneu") is not None:
        return sys.executable

    home = Path.home()
    candidates = (
        home / "tts_lab" / ".venv" / "bin" / "python",
        home / "tts_lab" / ".venv" / "Scripts" / "python.exe",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def pcm_float_to_wav_bytes(audio, sample_rate: int = 24000) -> bytes:
    """Chuyển mảng âm thanh float32 [-1, 1] sang WAV 16-bit mono trong RAM."""
    import numpy as np

    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        raise ValueError("VieNeu trả âm thanh rỗng")
    peak = float(np.max(np.abs(arr)))
    if peak > 0.99:
        arr = arr * (0.95 / peak)
    pcm = np.clip(arr * 32767.0, -32768.0, 32767.0).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(int(sample_rate))
        wav_file.writeframes(pcm)
    return buf.getvalue()


class VieNeuClient:
    """Client giữ worker VieNeu sống trong RAM để tổng hợp nhanh, không reload model."""

    def __init__(self, python_bin: str | None = None, mode: str | None = None):
        env_disabled = os.getenv("ROBOT_DISABLE_VIENEU", "").strip() == "1"
        self._python_bin = None if env_disabled else (python_bin or find_vieneu_python())
        self._mode = (mode or os.getenv("ROBOT_VIENEU_MODE") or DEFAULT_VIENEU_MODE).strip()
        self._worker_script = str(Path(__file__).resolve())
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._disabled = env_disabled or not bool(self._python_bin)
        self._last_error = ""
        self._available_voices: tuple[str, ...] = ()

    @property
    def available(self) -> bool:
        return not self._disabled and bool(self._python_bin)

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def available_voices(self) -> tuple[str, ...]:
        return self._available_voices

    def _read_json_line(self, proc: subprocess.Popen[str], timeout: float) -> dict | None:
        result: list[str] = []

        def _reader():
            try:
                assert proc.stdout is not None
                line = proc.stdout.readline()
                result.append(line)
            except Exception:
                result.append("")

        thread = threading.Thread(target=_reader, daemon=True)
        thread.start()
        thread.join(timeout)
        if thread.is_alive() or not result or not result[0]:
            return None
        try:
            return json.loads(result[0])
        except json.JSONDecodeError:
            return None

    def _ensure_started(self) -> bool:
        if self._disabled or not self._python_bin:
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True

        self._terminate_proc()
        env = os.environ.copy()
        env.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        env.setdefault("TOKENIZERS_PARALLELISM", "false")
        try:
            proc = subprocess.Popen(
                [self._python_bin, "-u", self._worker_script, "--mode", self._mode],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
                env=env,
            )
        except OSError as error:
            self._last_error = f"Không khởi chạy được worker VieNeu: {error}"
            self._disabled = True
            return False

        ready = self._read_json_line(proc, STARTUP_TIMEOUT_SECONDS)
        if not ready or not ready.get("ok"):
            self._last_error = (ready or {}).get("error") or "Worker VieNeu không sẵn sàng"
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
            self._disabled = True
            return False

        voices = ready.get("voices") or []
        self._available_voices = tuple(str(v) for v in voices)
        self._proc = proc
        self._last_error = ""
        return True

    def synthesize(self, text: str, voice: str = DEFAULT_VIENEU_VOICE, speed: float = 1.0) -> bytes | None:
        """Sinh WAV bytes trong RAM từ VieNeu-TTS, trả None nếu lỗi."""
        cleaned = " ".join(str(text or "").split())
        if not cleaned or self._disabled:
            return None

        with self._lock:
            for attempt in range(2):
                if not self._ensure_started():
                    return None
                proc = self._proc
                if proc is None or proc.stdin is None:
                    return None
                payload = json.dumps(
                    {
                        "text": cleaned,
                        "voice": voice or DEFAULT_VIENEU_VOICE,
                        "speed": max(0.75, min(1.35, float(speed))),
                    },
                    ensure_ascii=False,
                )
                try:
                    proc.stdin.write(payload + "\n")
                    proc.stdin.flush()
                except OSError as error:
                    self._last_error = str(error)
                    self._terminate_proc()
                    if attempt == 0:
                        continue
                    return None

                response = self._read_json_line(proc, SYNTH_TIMEOUT_SECONDS)
                if not response:
                    self._last_error = "VieNeu tổng hợp quá thời gian hoặc worker thoát đột ngột"
                    self._terminate_proc()
                    if attempt == 0:
                        continue
                    return None
                if not response.get("ok"):
                    self._last_error = str(response.get("error") or "Lỗi tổng hợp VieNeu")
                    return None
                wav_b64 = response.get("wav_b64")
                if not wav_b64:
                    self._last_error = "VieNeu không trả dữ liệu WAV"
                    return None
                try:
                    return base64.b64decode(wav_b64)
                except ValueError as error:
                    self._last_error = f"WAV base64 không hợp lệ: {error}"
                    return None
        return None

    def _terminate_proc(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                proc.stdin.flush()
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self._terminate_proc()


def _run_worker(mode: str) -> int:
    """Vòng lặp worker độc lập: chỉ ghi JSON vào stdout, đẩy log thư viện sang stderr."""
    protocol_out = sys.stdout
    sys.stdout = sys.stderr

    def emit(obj: dict) -> None:
        protocol_out.write(json.dumps(obj, ensure_ascii=False) + "\n")
        protocol_out.flush()

    try:
        from vieneu import Vieneu
    except Exception as error:
        emit({"ok": False, "error": f"Không import được vieneu: {error}"})
        return 1

    try:
        tts = Vieneu(mode=mode)
        raw_voices = tts.list_preset_voices() if hasattr(tts, "list_preset_voices") else []
        voice_ids = []
        for item in raw_voices:
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                voice_ids.append(str(item[1]))
            else:
                voice_ids.append(str(item))
        sample_rate = int(getattr(tts, "sample_rate", 24000))
    except Exception as error:
        emit({"ok": False, "error": f"Không khởi tạo được VieNeu({mode}): {error}"})
        return 1

    voice_cache: dict[str, object] = {}

    def resolve_voice(name: str):
        key = (name or "").strip()
        if not key or (voice_ids and key not in voice_ids):
            key = DEFAULT_VIENEU_VOICE if DEFAULT_VIENEU_VOICE in voice_ids else (voice_ids[0] if voice_ids else key)
        if key not in voice_cache:
            voice_cache[key] = tts.get_preset_voice(key) if hasattr(tts, "get_preset_voice") else key
        return key, voice_cache[key]

    emit({"ok": True, "ready": True, "mode": mode, "sample_rate": sample_rate, "voices": voice_ids})

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            emit({"ok": False, "error": "JSON không hợp lệ"})
            continue

        if req.get("cmd") == "quit":
            break

        text = str(req.get("text") or "").strip()
        if not text:
            emit({"ok": False, "error": "Thiếu văn bản cần đọc"})
            continue

        requested_voice = str(req.get("voice") or DEFAULT_VIENEU_VOICE)
        speed = max(0.75, min(1.35, float(req.get("speed", 1.0))))
        try:
            voice_id, voice_obj = resolve_voice(requested_voice)
            audio = tts.infer(text, voice=voice_obj, speed=speed, apply_watermark=False)
            wav_bytes = pcm_float_to_wav_bytes(audio, sample_rate=sample_rate)
            duration = round(len(audio) / float(sample_rate), 3)
            emit(
                {
                    "ok": True,
                    "voice": voice_id,
                    "sample_rate": sample_rate,
                    "duration": duration,
                    "wav_b64": base64.b64encode(wav_bytes).decode("ascii"),
                }
            )
        except Exception as error:
            emit({"ok": False, "error": str(error)})

    return 0


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    mode = os.getenv("ROBOT_VIENEU_MODE") or DEFAULT_VIENEU_MODE
    for idx, arg in enumerate(args):
        if arg == "--mode" and idx + 1 < len(args):
            mode = args[idx + 1]
    return _run_worker(mode)


if __name__ == "__main__":
    raise SystemExit(main())
