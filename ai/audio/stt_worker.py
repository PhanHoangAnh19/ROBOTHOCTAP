"""Worker bền vững cho STT tiếng Việt siêu nhanh (100% RAM, 0 byte ghi đĩa Q10/G5).

Hỗ trợ 3 lớp nhận dạng linh hoạt:
  1. Mặc định OFFLINE ưu tiên: Sherpa-ONNX Zipformer-VI INT8 (`~74 MB`, train trên tập
     `zzasdf/viet_iter3` ~70k giờ tiếng Việt, tốc độ ~0.1–0.38s/câu trên CPU, chạy mượt Pi 5).
  2. Dự phòng OFFLINE: Faster-Whisper INT8 (`small` x86_64 / `base` ARM Pi 5).
  3. Tùy chọn CLOUD (`--cloud-stt` / `ROBOT_CLOUD_STT=1`): Gemini Audio (`audio/wav` trong RAM),
     tự khóa về 100% OFFLINE khi `allow_cloud=False` (chế độ tâm sự riêng tư `t`) hoặc mất mạng.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import threading
import time


DEFAULT_STT_MODEL = "base" if platform.machine().lower() in ("aarch64", "arm64", "armv7l") else "small"
DEFAULT_STT_ENGINE = "auto"  # auto (zipformer -> whisper) | zipformer | whisper
DEFAULT_ZIPFORMER_REPO = "csukuangfj/sherpa-onnx-zipformer-vi-int8-2025-04-20"
DEFAULT_STT_LANGUAGE = "vi"
DEFAULT_CLOUD_STT_MODEL = "gemini-3.5-flash-lite"
GEMINI_STT_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
CLOUD_STT_PROMPT = (
    "Chép lại CHÍNH XÁC nguyên văn câu nói tiếng Việt (hoặc song ngữ Việt-Anh) trong đoạn ghi âm này. "
    "Chỉ trả về đúng câu nói, không giải thích. Nếu chỉ là im lặng hoặc tiếng ồn không có tiếng người thì trả về chuỗi rỗng."
)
STARTUP_TIMEOUT_SECONDS = 90.0
TRANSCRIBE_TIMEOUT_SECONDS = 30.0
CLOUD_STT_TIMEOUT_SECONDS = 8.0
VI_INITIAL_PROMPT = (
    "Cô Minh, Cô Lan, Cô Sunny, Thầy Khoa, Thầy Nam, Thầy Bi, "
    "Toán, Tiếng Việt, Tiếng Anh, Khoa học, Lịch sử, Địa lý, Mỹ thuật, Âm nhạc, "
    "chụp vở, xem bài này, đọc thư ba mẹ, đố vui, bé làm thầy, tâm sự, thoát tâm sự, "
    "nghỉ một chút, uống nước, yên lặng, sang bài mới, song ngữ, đọc lại, "
    "cộng, trừ, nhân, chia, phân số, xăng-ti-mét, con chưa hiểu."
)
_HALLUCINATION_EXACT = {
    "cảm ơn các bạn đã theo dõi",
    "cảm ơn các bạn đã theo dõi và hẹn gặp lại",
    "cảm ơn các bạn đã xem video",
    "cảm ơn các bạn đã lắng nghe",
    "hẹn gặp lại các bạn",
    "hẹn gặp lại các bạn trong những video tiếp theo",
    "chào mừng các bạn đã quay trở lại",
    "hãy đăng ký kênh",
    "hãy subscribe cho kênh ghiền mì gõ để không bỏ lỡ những video hấp dẫn",
    "thank you for watching",
    "thanks for watching",
    "thank you",
    "you",
    "ừ",
    "ờ",
    "à",
    "ơ",
    "...",
}
_HALLUCINATION_SUBSTRINGS = (
    "ghiền mì gõ",
    "đăng ký kênh",
    "subscribe",
    "subtitles by",
    "amara.org",
    "cảm ơn các bạn đã theo dõi",
    "cảm ơn các bạn đã xem video",
    "hẹn gặp lại các bạn trong",
)
_PROMPT_TEACHER_MARKERS = ("cô minh", "cô lan", "cô sunny", "thầy khoa", "thầy nam", "thầy bi")


def _load_env_key(name: str) -> str:
    val = os.getenv(name, "").strip()
    if val:
        return val
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.is_file():
        try:
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == name:
                    return v.strip().strip('"').strip("'")
        except OSError:
            pass
    return ""


def pcm_to_wav_bytes(pcm_s16le: bytes, sample_rate: int = 16000) -> bytes:
    """Đóng gói PCM 16-bit mono thành WAV hoàn toàn bằng bytes trong RAM (0 byte ghi đĩa Q10)."""
    usable = pcm_s16le if len(pcm_s16le) % 2 == 0 else pcm_s16le[:-1]
    sr = max(1, int(sample_rate))
    data_len = len(usable)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_len,
        b"WAVE",
        b"fmt ",
        16,
        1,          # PCM
        1,          # mono
        sr,
        sr * 2,     # byte_rate
        2,          # block_align
        16,         # bits_per_sample
        b"data",
        data_len,
    )
    return header + usable


def find_stt_python() -> str | None:
    """Tìm trình thông dịch Python có cài `sherpa_onnx` hoặc `faster_whisper`."""
    configured = os.getenv("ROBOT_STT_PYTHON", "").strip()
    if configured:
        expanded = Path(configured).expanduser()
        if expanded.is_file():
            return str(expanded)
        found = shutil.which(configured)
        if found:
            return found

    if (importlib.util.find_spec("sherpa_onnx") is not None
            or importlib.util.find_spec("faster_whisper") is not None):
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


def _normalize_asr_case(text: str) -> str:
    """Chuyển chữ IN HOA toàn phần của Zipformer-VI sang dạng câu tiếng Việt tự nhiên."""
    cleaned = " ".join(str(text or "").split()).strip()
    if not cleaned:
        return ""
    letters = [ch for ch in cleaned if ch.isalpha()]
    if letters and all(ch.isupper() for ch in letters):
        lowered = cleaned.lower()
        return lowered[0].upper() + lowered[1:]
    return cleaned


def clean_transcript(text: str) -> str:
    """Làm sạch kết quả STT và lọc ảo giác Whisper / âm 1 ký tự khi im lặng."""
    cleaned = _normalize_asr_case(text)
    if not cleaned:
        return ""
    norm = re.sub(r"[.!?,:;\"'()\[\]…]+", "", cleaned).strip().casefold()
    if not norm or norm in _HALLUCINATION_EXACT:
        return ""
    if any(sub in norm for sub in _HALLUCINATION_SUBSTRINGS):
        return ""
    teacher_hits = sum(1 for marker in _PROMPT_TEACHER_MARKERS if marker in norm)
    if teacher_hits >= 3:
        return ""
    return cleaned


class WhisperSTTClient:
    """Client STT đa tầng trong RAM (Zipformer-VI offline chính + Gemini Audio tùy chọn + Whisper dự phòng)."""

    def __init__(
        self,
        python_bin: str | None = None,
        model_size: str | None = None,
        language: str | None = None,
        *,
        engine: str | None = None,
        cloud_stt: bool | None = None,
    ):
        env_disabled = os.getenv("ROBOT_DISABLE_STT", "").strip() == "1"
        self._python_bin = None if env_disabled else (python_bin or find_stt_python())
        self._model_size = (model_size or os.getenv("ROBOT_STT_MODEL") or DEFAULT_STT_MODEL).strip()
        self._engine = (engine or os.getenv("ROBOT_STT_ENGINE") or DEFAULT_STT_ENGINE).strip().lower()
        self._language = (language or os.getenv("ROBOT_STT_LANGUAGE") or DEFAULT_STT_LANGUAGE).strip()
        if cloud_stt is None:
            cloud_stt = os.getenv("ROBOT_CLOUD_STT", "").strip() in ("1", "true", "yes", "on")
        self._cloud_stt = bool(cloud_stt) and not env_disabled
        self._cloud_model = (os.getenv("ROBOT_CLOUD_STT_MODEL") or os.getenv("GEMINI_MODEL") or DEFAULT_CLOUD_STT_MODEL).strip()
        self._worker_script = str(Path(__file__).resolve())
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._disabled = env_disabled or (not bool(self._python_bin) and not self._cloud_stt)
        self._active_engine = ""
        self._last_latency_ms = 0.0
        self._last_error = ""
        self._warmup_done = threading.Event()
        if self._disabled:
            self._warmup_done.set()

    @property
    def available(self) -> bool:
        return not self._disabled and (bool(self._python_bin) or self._cloud_stt)

    @property
    def model_size(self) -> str:
        return self._active_engine or self._model_size

    @property
    def active_engine(self) -> str:
        return self._active_engine

    @property
    def cloud_stt_enabled(self) -> bool:
        return self._cloud_stt

    @property
    def last_latency_ms(self) -> float:
        return self._last_latency_ms

    @property
    def last_error(self) -> str:
        return self._last_error

    def wait_ready(self, timeout: float = 0.0) -> bool:
        """Chờ ngắn gọn luồng warm_up_async (nếu có) để câu nói đầu tiên không bị nghẽn lock."""
        if self._warmup_done.is_set() or timeout <= 0.0:
            return self._warmup_done.is_set()
        return self._warmup_done.wait(timeout=timeout)

    def _read_json_line(self, proc: subprocess.Popen[str], timeout: float) -> dict | None:
        result: list[str] = []

        def _reader():
            try:
                assert proc.stdout is not None
                result.append(proc.stdout.readline())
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
                [
                    self._python_bin,
                    "-u",
                    self._worker_script,
                    "--model",
                    self._model_size,
                    "--engine",
                    self._engine,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
                env=env,
            )
        except OSError as error:
            self._last_error = f"Không khởi chạy được worker STT: {error}"
            if not self._cloud_stt:
                self._disabled = True
            return False

        ready = self._read_json_line(proc, STARTUP_TIMEOUT_SECONDS)
        if not ready or not ready.get("ok"):
            self._last_error = (ready or {}).get("error") or "Worker STT không sẵn sàng"
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
            if not self._cloud_stt:
                self._disabled = True
            return False

        self._proc = proc
        self._active_engine = str(ready.get("engine") or ready.get("model") or self._model_size)
        self._last_error = ""
        return True

    def warm_up(self) -> bool:
        """Nạp trước model STT offline trong RAM để lượt nghe đầu tiên phản hồi tức thì."""
        try:
            with self._lock:
                if not self._python_bin:
                    return bool(self._cloud_stt)
                return self._ensure_started()
        finally:
            self._warmup_done.set()

    def warm_up_async(self) -> threading.Thread | None:
        """Nạp trước model STT trên luồng nền để không làm đứng giao diện khởi động Pi 5."""
        if not self.available or not self._python_bin:
            self._warmup_done.set()
            return None
        self._warmup_done.clear()
        thread = threading.Thread(target=self.warm_up, daemon=True, name="stt-warmup")
        thread.start()
        return thread

    def _transcribe_gemini_audio(self, pcm_s16le: bytes, sample_rate: int = 16000) -> str | None:
        """Nhận dạng giọng nói qua Gemini Audio trong RAM (chỉ dùng khi bật --cloud-stt và allow_cloud=True)."""
        api_key = _load_env_key("GEMINI_API_KEY")
        if not api_key:
            return None
        import requests

        wav_bytes = pcm_to_wav_bytes(pcm_s16le, sample_rate=sample_rate)
        payload = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": CLOUD_STT_PROMPT},
                    {
                        "inline_data": {
                            "mime_type": "audio/wav",
                            "data": base64.b64encode(wav_bytes).decode("ascii"),
                        }
                    },
                ],
            }],
            "generationConfig": {
                "temperature": 0.0,
                "maxOutputTokens": 128,
            },
        }
        try:
            resp = requests.post(
                GEMINI_STT_URL.format(model=self._cloud_model),
                params={"key": api_key},
                json=payload,
                timeout=CLOUD_STT_TIMEOUT_SECONDS,
            )
            if not resp.ok:
                self._last_error = f"Gemini Audio HTTP {resp.status_code}"
                return None
            body = resp.json()
            candidates = body.get("candidates") or []
            if not candidates:
                return ""
            parts = (candidates[0].get("content") or {}).get("parts") or []
            raw_text = "".join(
                str(p.get("text", "")) for p in parts if isinstance(p, dict) and not p.get("thought")
            ).strip()
            self._active_engine = f"gemini-audio:{self._cloud_model}"
            self._last_error = ""
            return clean_transcript(raw_text)
        except Exception as error:
            self._last_error = f"Gemini Audio fallback offline: {type(error).__name__}"
            return None

    def transcribe_pcm(
        self,
        pcm_s16le: bytes,
        sample_rate: int = 16000,
        language: str | None = None,
        *,
        allow_cloud: bool = True,
    ) -> str:
        """Nhận dạng PCM 16-bit mono trong RAM -> chuỗi văn bản sạch (0 byte đĩa)."""
        if not pcm_s16le or self._disabled:
            return ""
        t0 = time.perf_counter()

        # Khi bật --cloud-stt và được phép dùng mạng (KHÔNG ở chế độ tâm sự t), ưu tiên Gemini Audio
        if self._cloud_stt and allow_cloud:
            cloud_text = self._transcribe_gemini_audio(pcm_s16le, sample_rate=sample_rate)
            if cloud_text is not None:
                self._last_latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                return cloud_text

        if not self._python_bin:
            self._last_latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return ""

        lang = (language or self._language or DEFAULT_STT_LANGUAGE).strip()
        pcm_b64 = base64.b64encode(pcm_s16le).decode("ascii")

        with self._lock:
            for attempt in range(2):
                if not self._ensure_started():
                    return ""
                proc = self._proc
                if proc is None or proc.stdin is None:
                    return ""
                payload = json.dumps(
                    {
                        "pcm_b64": pcm_b64,
                        "sample_rate": int(sample_rate),
                        "language": lang,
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
                    return ""

                response = self._read_json_line(proc, TRANSCRIBE_TIMEOUT_SECONDS)
                if not response:
                    self._last_error = "STT quá thời gian hoặc worker thoát đột ngột"
                    self._terminate_proc()
                    if attempt == 0:
                        continue
                    return ""
                if not response.get("ok"):
                    self._last_error = str(response.get("error") or "Lỗi nhận dạng STT")
                    return ""
                if response.get("engine"):
                    self._active_engine = str(response["engine"])
                self._last_error = ""
                self._last_latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                return clean_transcript(response.get("text", ""))
        return ""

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


def _load_zipformer_recognizer(cpu_threads: int):
    """Nạp Sherpa-ONNX Zipformer-VI INT8 từ cache cục bộ (hoặc tải 1 lần ~74 MB)."""
    import sherpa_onnx
    from huggingface_hub import snapshot_download

    repo_id = os.getenv("ROBOT_ZIPFORMER_REPO", DEFAULT_ZIPFORMER_REPO).strip() or DEFAULT_ZIPFORMER_REPO
    patterns = ["*.onnx", "tokens.txt", "bpe.model"]
    try:
        model_dir = snapshot_download(repo_id=repo_id, allow_patterns=patterns, local_files_only=True)
    except Exception:
        model_dir = snapshot_download(repo_id=repo_id, allow_patterns=patterns)

    def _find(prefix: str) -> str:
        for fname in sorted(os.listdir(model_dir)):
            if fname.startswith(prefix) and fname.endswith(".onnx"):
                return os.path.join(model_dir, fname)
        raise FileNotFoundError(f"Thiếu file {prefix}*.onnx trong {model_dir}")

    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=_find("encoder"),
        decoder=_find("decoder"),
        joiner=_find("joiner"),
        tokens=os.path.join(model_dir, "tokens.txt"),
        num_threads=cpu_threads,
        sample_rate=16000,
        feature_dim=80,
        decoding_method="greedy_search",
    )


def _run_worker(model_size: str, engine: str = DEFAULT_STT_ENGINE) -> int:
    """Vòng lặp worker độc lập: ưu tiên Zipformer-VI INT8 (~0.1-0.38s), dự phòng Faster-Whisper."""
    protocol_out = sys.stdout
    sys.stdout = sys.stderr

    def emit(obj: dict) -> None:
        protocol_out.write(json.dumps(obj, ensure_ascii=False) + "\n")
        protocol_out.flush()

    try:
        import numpy as np
    except Exception as error:
        emit({"ok": False, "error": f"Không import được numpy: {error}"})
        return 1

    raw_threads = os.getenv("ROBOT_STT_THREADS", "").strip()
    cpu_threads = int(raw_threads) if raw_threads.isdigit() and int(raw_threads) > 0 else min(4, os.cpu_count() or 4)

    zipformer = None
    whisper_model = None
    active_engine = ""
    errors: list[str] = []

    if engine in ("auto", "zipformer"):
        try:
            zipformer = _load_zipformer_recognizer(cpu_threads)
            active_engine = "zipformer-vi-int8"
        except Exception as error:
            errors.append(f"zipformer: {error}")
            if engine == "zipformer":
                emit({"ok": False, "error": f"Không nạp được Zipformer-VI: {error}"})
                return 1

    if zipformer is None:
        try:
            from faster_whisper import WhisperModel
            whisper_model = WhisperModel(model_size, device="cpu", compute_type="int8", cpu_threads=cpu_threads)
            active_engine = f"whisper-{model_size}"
        except Exception as error:
            errors.append(f"whisper: {error}")
            emit({"ok": False, "error": f"Không nạp được bộ nhận dạng STT ({'; '.join(errors)})"})
            return 1

    emit({"ok": True, "ready": True, "model": model_size, "engine": active_engine})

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

        pcm_b64 = req.get("pcm_b64")
        if not pcm_b64:
            emit({"ok": True, "text": "", "engine": active_engine})
            continue

        try:
            raw = base64.b64decode(pcm_b64)
            if len(raw) < 2:
                emit({"ok": True, "text": "", "engine": active_engine})
                continue
            if len(raw) % 2 == 1:
                raw = raw[:-1]
            arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            # Bỏ qua im lặng tuyệt đối trong RAM (0ms)
            if float(np.sqrt(np.mean(arr * arr))) < 0.0025:
                emit({"ok": True, "text": "", "engine": active_engine})
                continue
            sr = int(req.get("sample_rate") or 16000)
            if sr != 16000 and arr.size > 1:
                target_len = max(1, int(round(arr.size * 16000.0 / float(sr))))
                arr = np.interp(
                    np.linspace(0, arr.size - 1, target_len),
                    np.arange(arr.size),
                    arr,
                ).astype(np.float32)

            if zipformer is not None:
                stream = zipformer.create_stream()
                stream.accept_waveform(16000, arr)
                zipformer.decode_stream(stream)
                text = clean_transcript(stream.result.text)
            else:
                lang = str(req.get("language") or DEFAULT_STT_LANGUAGE).strip() or DEFAULT_STT_LANGUAGE
                if lang == "auto":
                    lang = DEFAULT_STT_LANGUAGE
                segments, _info = whisper_model.transcribe(
                    arr,
                    language=lang,
                    beam_size=1,
                    vad_filter=True,
                    vad_parameters={
                        "threshold": 0.45,
                        "min_speech_duration_ms": 200,
                        "min_silence_duration_ms": 400,
                        "speech_pad_ms": 200,
                    },
                    no_speech_threshold=0.65,
                    log_prob_threshold=-1.25,
                    compression_ratio_threshold=2.2,
                    condition_on_previous_text=False,
                    initial_prompt=VI_INITIAL_PROMPT,
                )
                kept = []
                for seg in segments:
                    if getattr(seg, "no_speech_prob", 0.0) >= 0.65:
                        continue
                    if getattr(seg, "avg_logprob", 0.0) < -1.25:
                        continue
                    if getattr(seg, "compression_ratio", 0.0) > 2.2:
                        continue
                    piece = seg.text.strip()
                    if piece:
                        kept.append(piece)
                text = clean_transcript(" ".join(kept))
            emit({"ok": True, "text": text, "engine": active_engine})
        except Exception as error:
            emit({"ok": False, "error": str(error)})

    return 0


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    model_size = os.getenv("ROBOT_STT_MODEL") or DEFAULT_STT_MODEL
    engine = (os.getenv("ROBOT_STT_ENGINE") or DEFAULT_STT_ENGINE).strip().lower()
    for idx, arg in enumerate(args):
        if arg == "--model" and idx + 1 < len(args):
            model_size = args[idx + 1]
        elif arg == "--engine" and idx + 1 < len(args):
            engine = args[idx + 1].strip().lower()
    return _run_worker(model_size, engine=engine)


if __name__ == "__main__":
    raise SystemExit(main())
