"""Thu âm micro hoàn toàn trong RAM (0 byte ghi đĩa Q10) + tự dừng khi im lặng + chống tự nghe vọng."""

from __future__ import annotations

import array
from collections import deque
import importlib.util
import math
import os
import re
import shutil
import subprocess
import sys
import threading
from time import monotonic, sleep
import unicodedata


SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2
CHUNK_MS = 100
CHUNK_BYTES = int(SAMPLE_RATE * SAMPLE_WIDTH * CHUNK_MS / 1000)  # 3200 bytes = 100ms
DEFAULT_MIN_RMS = 380.0
DEFAULT_MIN_SPEECH_CHUNKS = 3
DEFAULT_SILENCE_SECONDS = 1.2
DEFAULT_MAX_SECONDS = 7.0
DEFAULT_START_TIMEOUT = 4.0
DEFAULT_ECHO_GUARD_SECONDS = 1.1
CLIP_WARNING_RATIO = 0.12

_AUTO_NOISE_FILLERS = {
    "a", "aa", "ah", "alo", "a lo", "da", "e", "em", "ha", "hi", "hmm",
    "hm", "huh", "khong", "o", "oh", "ok", "okay", "u", "uh", "um", "vang",
}


def _strip_accents_words(text: str) -> list[str]:
    raw = str(text or "").strip().lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFKD", raw)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.findall(r"[a-z0-9]+", ascii_only)


def is_self_echo(transcript: str, last_spoken: str) -> bool:
    """Chặn micro thu nhầm chính tiếng loa của robot vừa phát để triệt vòng lặp tự thoại."""
    t_words = _strip_accents_words(transcript)
    s_words = _strip_accents_words(last_spoken)
    if not t_words or not s_words:
        return False
    t_joined = " ".join(t_words)
    s_joined = " ".join(s_words)
    if len(t_words) >= 2 and t_joined in s_joined:
        return True
    if len(t_words) >= 2:
        t_set = set(t_words)
        s_set = set(s_words)
        overlap = len(t_set & s_set) / float(len(t_set))
        if overlap >= 0.55:
            return True
    return False


def _is_auto_noise_filler(transcript: str) -> bool:
    """Lọc các âm thở/từ đệm 1 âm tiết dễ bị Whisper sinh ảo khi đang mở mic tự động."""
    words = _strip_accents_words(transcript)
    if not words:
        return True
    joined = " ".join(words)
    if joined in _AUTO_NOISE_FILLERS:
        return True
    if len(words) == 1 and len(words[0]) <= 2:
        return True
    return False


def _highpass_samples(samples: array.array, sample_rate: int, cutoff_hz: float, passes: int = 2) -> list[float]:
    """Lọc thông cao IIR nhanh trong RAM để loại bỏ tiếng ù quạt/điện 50–150Hz trước VAD & STT."""
    n = len(samples)
    if n < 2:
        return [float(v) for v in samples]
    mean_val = sum(samples) / float(n)
    data = [float(v) - mean_val for v in samples]
    dt = 1.0 / float(max(1, sample_rate))
    rc = 1.0 / (2.0 * math.pi * float(max(10.0, cutoff_hz)))
    alpha = rc / (rc + dt)
    for _ in range(max(1, int(passes))):
        out = [0.0] * n
        prev_x = data[0]
        prev_y = 0.0
        for i in range(n):
            x = data[i]
            y = alpha * (prev_y + x - prev_x)
            out[i] = y
            prev_x = x
            prev_y = y
        data = out
    return data


def pcm_clip_ratio(chunk: bytes) -> float:
    """Tỷ lệ mẫu bị chạm trần biên độ (clipping/rè mic) trong một đoạn PCM 16-bit."""
    if not chunk or len(chunk) < 2:
        return 0.0
    usable = chunk if len(chunk) % 2 == 0 else chunk[:-1]
    samples = array.array("h")
    samples.frombytes(usable)
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return 0.0
    clipped = sum(1 for s in samples if s <= -32700 or s >= 32700)
    return clipped / float(len(samples))


def speech_band_rms(chunk: bytes, sample_rate: int = SAMPLE_RATE) -> float:
    """Đo năng lượng giọng nói sau khi lọc thông cao 250Hz (triệt ù quạt 50–100Hz làm kẹt VAD)."""
    if not chunk or len(chunk) < 4:
        return pcm_rms(chunk)
    usable = chunk if len(chunk) % 2 == 0 else chunk[:-1]
    samples = array.array("h")
    samples.frombytes(usable)
    if sys.byteorder != "little":
        samples.byteswap()
    filtered = _highpass_samples(samples, sample_rate, cutoff_hz=250.0, passes=2)
    if not filtered:
        return 0.0
    return math.sqrt(sum(v * v for v in filtered) / float(len(filtered)))


def preprocess_pcm_for_stt(pcm_s16le: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """
    Tiền xử lý âm thanh 100% trong RAM trước khi gửi STT:
      1. Lọc thông cao bậc 2 (180Hz) loại triệt để tiếng ù quạt laptop/điện 50–100Hz & lệch DC.
      2. Tự động cân âm lượng (AGC nhẹ, tối đa 6x) cho bé nói nhỏ hoặc hạ gọn khi tín hiệu quá lớn.
    """
    if not pcm_s16le or len(pcm_s16le) < 4:
        return pcm_s16le
    usable = pcm_s16le if len(pcm_s16le) % 2 == 0 else pcm_s16le[:-1]
    samples = array.array("h")
    samples.frombytes(usable)
    if sys.byteorder != "little":
        samples.byteswap()
    if len(samples) < 2:
        return pcm_s16le

    filtered = _highpass_samples(samples, sample_rate, cutoff_hz=180.0, passes=2)
    peak = max((abs(v) for v in filtered), default=0.0)
    if peak < 120.0:
        return pcm_s16le

    target_peak = 32767.0 * 0.72
    gain = min(6.0, target_peak / peak) if peak < target_peak else (target_peak / peak)
    out = array.array("h", (max(-32768, min(32767, int(round(v * gain)))) for v in filtered))
    if sys.byteorder != "little":
        out.byteswap()
    return out.tobytes()


def pcm_rms(chunk: bytes) -> float:
    """Tính biên độ RMS (0..32768) cho một đoạn PCM 16-bit little-endian mono."""
    if not chunk or len(chunk) < 2:
        return 0.0
    usable = chunk if len(chunk) % 2 == 0 else chunk[:-1]
    samples = array.array("h")
    samples.frombytes(usable)
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return 0.0
    total = sum(s * s for s in samples)
    return math.sqrt(total / len(samples))


def _audio_env() -> dict[str, str]:
    """Bổ sung XDG_RUNTIME_DIR nếu tiến trình chạy ngoài desktop session (vd systemd/SSH)."""
    env = os.environ.copy()
    if sys.platform != "win32" and not env.get("XDG_RUNTIME_DIR") and hasattr(os, "getuid"):
        runtime_dir = f"/run/user/{os.getuid()}"
        if os.path.isdir(runtime_dir):
            env["XDG_RUNTIME_DIR"] = runtime_dir
    return env


def _iter_mic_backends() -> list[tuple[str, list[str]]]:
    """Trả danh sách công cụ thu âm PCM raw 16kHz mono theo thứ tự ưu tiên."""
    preferred = os.getenv("ROBOT_MIC_BACKEND", "").strip().lower()
    alsa_dev = os.getenv("ROBOT_MIC_DEVICE", "plughw:0,0").strip() or "plughw:0,0"

    def _probe(name: str) -> tuple[str, list[str]] | None:
        if name == "parec":
            exe = shutil.which("parec")
            if exe:
                return ("parec", [exe, "--format=s16le", "--rate=16000", "--channels=1", "--raw"])
        elif name == "pw-record":
            exe = shutil.which("pw-record")
            if exe:
                return ("pw-record", [exe, "--format=s16", "--rate=16000", "--channels=1", "--container=raw", "-"])
        elif name == "arecord":
            exe = shutil.which("arecord")
            if exe:
                return ("arecord", [exe, "-q", "-D", alsa_dev, "-f", "S16_LE", "-r", "16000", "-c", "1", "-t", "raw"])
        elif name == "sounddevice":
            if importlib.util.find_spec("sounddevice") is not None:
                return ("sounddevice", [])
        return None

    if preferred:
        one = _probe(preferred)
        return [one] if one is not None else []

    order = ("sounddevice",) if sys.platform == "win32" else ("parec", "arecord", "pw-record", "sounddevice")
    found = []
    for candidate in order:
        item = _probe(candidate)
        if item is not None:
            found.append(item)
    return found


def find_mic_backend() -> tuple[str, list[str]] | None:
    """Tìm công cụ thu âm PCM raw 16kHz mono khả dụng (PipeWire/Pulse/ALSA/sounddevice)."""
    backends = _iter_mic_backends()
    return backends[0] if backends else None


def record_utterance_from_chunks(
    chunk_iter,
    *,
    sample_rate: int = SAMPLE_RATE,
    chunk_ms: int = CHUNK_MS,
    max_seconds: float = DEFAULT_MAX_SECONDS,
    silence_seconds: float = DEFAULT_SILENCE_SECONDS,
    start_timeout: float = DEFAULT_START_TIMEOUT,
    energy_threshold: float | None = None,
    baseline_noise_floor: float | None = None,
    min_speech_chunks: int = DEFAULT_MIN_SPEECH_CHUNKS,
    stop_event: threading.Event | None = None,
    is_cancelled_fn=None,
) -> tuple[bytes, dict]:
    """Đọc luồng chunk PCM 16-bit mono, tự cân nhiễu nền và tự dừng sau khoảng im lặng."""
    chunk_sec = max(0.01, float(chunk_ms) / 1000.0)
    pre_roll_chunks = max(1, int(round(0.3 / chunk_sec)))
    calib_chunks = max(1, int(round(0.25 / chunk_sec)))
    max_chunks = max(1, int(round(float(max_seconds) / chunk_sec)))
    start_limit_chunks = max(calib_chunks + 1, int(round(float(start_timeout) / chunk_sec)))
    silence_limit_chunks = max(1, int(round(float(silence_seconds) / chunk_sec)))

    pre_roll: deque[bytes] = deque(maxlen=pre_roll_chunks)
    collected: list[bytes] = []
    ambient_samples: list[float] = []
    ambient_clips: list[float] = []
    if energy_threshold is None:
        env_thr = os.getenv("ROBOT_MIC_THRESHOLD", "").strip()
        if env_thr:
            try:
                val = float(env_thr)
                if math.isfinite(val) and val > 0:
                    energy_threshold = val
            except ValueError:
                pass
    threshold = float(energy_threshold) if energy_threshold is not None else DEFAULT_MIN_RMS
    known_threshold = None
    if energy_threshold is None and baseline_noise_floor is not None and baseline_noise_floor >= 0.0:
        known_threshold = max(DEFAULT_MIN_RMS, float(baseline_noise_floor) * 1.65 + 180.0)
        threshold = known_threshold

    speech_started = False
    silent_run = 0
    total_chunks = 0
    speech_chunks = 0
    rms_peak = 0.0
    observed_noise_floor = None
    cancelled = False

    for chunk in chunk_iter:
        if stop_event is not None and stop_event.is_set():
            cancelled = True
            break
        if is_cancelled_fn is not None and is_cancelled_fn():
            cancelled = True
            break
        if not chunk:
            break

        total_chunks += 1
        level = speech_band_rms(chunk, sample_rate=sample_rate)
        if level > rms_peak:
            rms_peak = level

        if not speech_started:
            pre_roll.append(chunk)
            if energy_threshold is None and total_chunks <= calib_chunks:
                # Nếu đã biết nền phòng từ cửa sổ trước và bé bắt đầu nói NGAY đầu cửa sổ -> bắt giọng liền, không để giọng nói làm hỏng noise_floor!
                if known_threshold is not None and level >= known_threshold:
                    speech_started = True
                    collected.extend(pre_roll)
                    pre_roll.clear()
                    speech_chunks += 1
                    silent_run = 0
                    continue
                ambient_samples.append(level)
                ambient_clips.append(pcm_clip_ratio(chunk))
                if len(ambient_samples) == calib_chunks:
                    noise_floor = min(ambient_samples)
                    if baseline_noise_floor is not None and baseline_noise_floor >= 0.0:
                        noise_floor = min(noise_floor, float(baseline_noise_floor) * 1.25 + 60.0)
                    observed_noise_floor = noise_floor
                    # Không khóa trần cứng 2400 để máy có mic gain cao không bị kẹt thu hết 7s tiếng ồn
                    threshold = max(DEFAULT_MIN_RMS, noise_floor * 1.65 + 180.0)
                continue

            if level >= threshold:
                speech_started = True
                collected.extend(pre_roll)
                pre_roll.clear()
                speech_chunks += 1
                silent_run = 0
            elif total_chunks >= start_limit_chunks:
                break
        else:
            collected.append(chunk)
            if level >= threshold * 0.72:
                speech_chunks += 1
                silent_run = 0
            else:
                silent_run += 1
            if silent_run >= silence_limit_chunks:
                break
            if len(collected) >= max_chunks:
                break

    min_required = max(1, int(min_speech_chunks))
    detected = bool(speech_started and not cancelled and speech_chunks >= min_required)
    pcm_data = b"".join(collected) if detected else b""
    duration_s = round(len(pcm_data) / float(sample_rate * SAMPLE_WIDTH), 2) if pcm_data else 0.0
    avg_clip = (sum(ambient_clips) / float(len(ambient_clips))) if ambient_clips else 0.0
    if observed_noise_floor is None and ambient_samples:
        observed_noise_floor = min(ambient_samples)
    stats = {
        "speech_detected": detected,
        "duration_s": duration_s,
        "rms_peak": round(rms_peak, 1),
        "threshold": round(threshold, 1),
        "noise_floor": round(observed_noise_floor, 1) if observed_noise_floor is not None else None,
        "speech_chunks": speech_chunks,
        "clipped": bool(avg_clip >= CLIP_WARNING_RATIO),
        "clip_pct": round(avg_clip * 100.0, 1),
        "cancelled": cancelled,
    }
    return pcm_data, stats


def _iter_subprocess_chunks(cmd: list[str], chunk_bytes: int, stop_event: threading.Event | None = None):
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
        env=_audio_env(),
    )
    yielded = 0
    try:
        assert proc.stdout is not None
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            buf = bytearray()
            while len(buf) < chunk_bytes:
                part = proc.stdout.read(chunk_bytes - len(buf))
                if not part:
                    break
                buf.extend(part)
            if not buf:
                break
            yielded += 1
            yield bytes(buf)
        if yielded == 0 and proc.poll() not in (None, 0):
            raise RuntimeError(f"Trình thu âm '{cmd[0]}' thoát với mã {proc.returncode}")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=1.5)
            except Exception:
                pass


def _pick_sounddevice_input(sd, sample_rate: int):
    """Chọn thiết bị input hỗ trợ 16kHz mono (ưu tiên sysdefault/pipewire/pulse/default)."""
    try:
        devices = sd.query_devices()
    except Exception:
        return None
    preferred_names = ("pipewire", "pulse", "sysdefault", "default")
    candidates = []
    for idx, dev in enumerate(devices):
        if int(dev.get("max_input_channels", 0)) < 1:
            continue
        name = str(dev.get("name", "")).lower()
        rank = next((i for i, tag in enumerate(preferred_names) if tag in name), len(preferred_names))
        candidates.append((rank, idx))
    candidates.sort()
    for _rank, idx in candidates:
        try:
            sd.check_input_settings(device=idx, samplerate=sample_rate, channels=1, dtype="int16")
            return idx
        except Exception:
            continue
    return None


def _iter_sounddevice_chunks(sample_rate: int, chunk_ms: int, stop_event: threading.Event | None = None):
    import sounddevice as sd

    frames = max(160, int(sample_rate * chunk_ms / 1000))
    device = _pick_sounddevice_input(sd, sample_rate)
    with sd.RawInputStream(
        device=device,
        samplerate=sample_rate,
        channels=1,
        dtype="int16",
        blocksize=frames,
    ) as stream:
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            data, _overflowed = stream.read(frames)
            yield bytes(data)


def record_utterance(
    *,
    max_seconds: float = DEFAULT_MAX_SECONDS,
    silence_seconds: float = DEFAULT_SILENCE_SECONDS,
    start_timeout: float = DEFAULT_START_TIMEOUT,
    energy_threshold: float | None = None,
    baseline_noise_floor: float | None = None,
    stop_event: threading.Event | None = None,
    is_cancelled_fn=None,
) -> tuple[bytes, dict]:
    """Thu một lượt nói thật từ micro vào RAM (0 byte đĩa), tự dự phòng backend nếu lỗi."""
    backends = _iter_mic_backends()
    if not backends:
        return b"", {
            "speech_detected": False,
            "duration_s": 0.0,
            "rms_peak": 0.0,
            "threshold": float(energy_threshold or DEFAULT_MIN_RMS),
            "cancelled": False,
            "backend": "none",
            "error": "Không tìm thấy công cụ thu âm (parec/arecord/pw-record/sounddevice)",
        }

    last_error = ""
    last_name = backends[0][0]
    for name, cmd in backends:
        last_name = name
        try:
            if name == "sounddevice":
                chunk_iter = _iter_sounddevice_chunks(SAMPLE_RATE, CHUNK_MS, stop_event=stop_event)
            else:
                chunk_iter = _iter_subprocess_chunks(cmd, CHUNK_BYTES, stop_event=stop_event)
            pcm, stats = record_utterance_from_chunks(
                chunk_iter,
                sample_rate=SAMPLE_RATE,
                chunk_ms=CHUNK_MS,
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                start_timeout=start_timeout,
                energy_threshold=energy_threshold,
                baseline_noise_floor=baseline_noise_floor,
                stop_event=stop_event,
                is_cancelled_fn=is_cancelled_fn,
            )
            stats["backend"] = name
            stats["error"] = ""
            return pcm, stats
        except (OSError, RuntimeError, Exception) as error:
            last_error = str(error)
            continue

    return b"", {
        "speech_detected": False,
        "duration_s": 0.0,
        "rms_peak": 0.0,
        "threshold": float(energy_threshold or DEFAULT_MIN_RMS),
        "cancelled": False,
        "backend": last_name,
        "error": last_error,
    }


class MicVoiceController:
    """Bộ điều phối micro nền cho chế độ bấm phím `m` và chế độ rảnh tay `--mic-auto`."""

    def __init__(
        self,
        stt_client,
        on_transcript,
        *,
        is_busy_fn=None,
        on_state=None,
        on_error=None,
        allow_cloud_fn=None,
        auto_listen: bool = False,
        echo_guard_seconds: float = DEFAULT_ECHO_GUARD_SECONDS,
        language: str = "vi",
        record_fn=None,
    ):
        self._stt = stt_client
        self._on_transcript = on_transcript
        self._is_busy_fn = is_busy_fn or (lambda: False)
        self._on_state = on_state
        self._on_error = on_error
        self._allow_cloud_fn = allow_cloud_fn or (lambda: True)
        self._auto_listen = bool(auto_listen)
        self._echo_guard_seconds = max(0.0, float(echo_guard_seconds))
        self._language = language
        self._record_fn = record_fn or record_utterance

        self._stop = threading.Event()
        self._trigger = threading.Event()
        self._state_lock = threading.Lock()
        self._state = "idle"
        self._last_error = ""
        self._last_reported_error = ""
        self._consecutive_errors = 0
        self._last_busy_at = 0.0
        self._rolling_noise_floor: float | None = None
        self._thread: threading.Thread | None = None

    @property
    def state(self) -> str:
        with self._state_lock:
            return self._state

    @property
    def last_error(self) -> str:
        with self._state_lock:
            return self._last_error

    def _report_error(self, message: str, *, manual: bool = False) -> None:
        msg = str(message or "").strip()
        should_notify = False
        with self._state_lock:
            self._last_error = msg
            if not msg:
                self._last_reported_error = ""
                self._consecutive_errors = 0
            else:
                self._consecutive_errors += 1
                if manual or msg != self._last_reported_error:
                    self._last_reported_error = msg
                    should_notify = True
        if should_notify and self._on_error is not None:
            try:
                self._on_error(msg)
            except Exception:
                pass

    @property
    def auto_listen(self) -> bool:
        return self._auto_listen

    def set_auto_listen(self, enabled: bool) -> None:
        self._auto_listen = bool(enabled)

    def _set_state(self, value: str) -> None:
        with self._state_lock:
            changed = self._state != value
            self._state = value
        if changed and self._on_state is not None:
            try:
                self._on_state(value)
            except Exception:
                pass

    def _in_echo_guard(self, now: float | None = None) -> bool:
        t = monotonic() if now is None else now
        if self._is_busy_fn():
            self._last_busy_at = t
            return True
        if self._last_busy_at > 0.0 and (t - self._last_busy_at) < self._echo_guard_seconds:
            return True
        return False

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def trigger_once(self) -> bool:
        """Kích hoạt một lượt lắng nghe chủ động (từ phím `m` hoặc nút bấm vật lý)."""
        if self._stop.is_set() or not getattr(self._stt, "available", True):
            return False
        if self.state != "idle":
            return False
        if self._thread is None or not self._thread.is_alive():
            self.start()
        self._trigger.set()
        return True

    def _listen_and_dispatch(self, *, manual: bool) -> None:
        if self._in_echo_guard():
            if not manual:
                return
            # Người dùng chủ động bấm phím 'm': chờ hết khoảng echo_guard ngắn thay vì nuốt mất lượt bấm
            deadline = monotonic() + max(0.2, self._echo_guard_seconds + 0.15)
            while not self._stop.is_set() and self._in_echo_guard():
                if monotonic() >= deadline:
                    self._report_error("Loa hoặc AI đang bận, con đợi 1 giây rồi bấm m nói nha.", manual=True)
                    return
                self._stop.wait(timeout=0.05)
            if self._stop.is_set():
                return

        self._set_state("listening")
        rec_kwargs = {
            "max_seconds": DEFAULT_MAX_SECONDS,
            "silence_seconds": DEFAULT_SILENCE_SECONDS,
            "start_timeout": DEFAULT_START_TIMEOUT if manual else 3.0,
            "stop_event": self._stop,
            "is_cancelled_fn": (lambda: (not manual) and self._is_busy_fn()),
        }
        if self._record_fn is record_utterance and self._rolling_noise_floor is not None:
            rec_kwargs["baseline_noise_floor"] = self._rolling_noise_floor
        pcm, stats = self._record_fn(**rec_kwargs)

        # Cập nhật nền phòng trượt từ các cửa sổ yên tĩnh (chỉ kéo theo nền êm, không để tiếng nói làm hỏng)
        nf = stats.get("noise_floor")
        if isinstance(nf, (int, float)) and not stats.get("speech_detected") and not stats.get("error"):
            if self._rolling_noise_floor is None:
                self._rolling_noise_floor = float(nf)
            else:
                self._rolling_noise_floor = 0.7 * self._rolling_noise_floor + 0.3 * float(nf)

        if self._stop.is_set() or not pcm or not stats.get("speech_detected"):
            err = str(stats.get("error") or "").strip()
            if err:
                self._report_error(err, manual=manual)
            elif stats.get("clipped"):
                clip_pct = stats.get("clip_pct", 0.0)
                self._report_error(
                    f"Micro đang bị quá tải/rè nền ({clip_pct:.0f}% clip) — hãy hạ Mic Input xuống 40-55% để nghe siêu rõ.",
                    manual=manual,
                )
            elif manual and not self._stop.is_set() and not stats.get("cancelled"):
                self._report_error("Chưa nghe rõ tiếng nói từ micro.", manual=True)
            else:
                # Thu nền bình thường nhưng bé chưa nói -> xóa trạng thái lỗi thiết bị cũ nếu mic đã sống lại
                with self._state_lock:
                    if not err:
                        self._consecutive_errors = 0
                        self._last_reported_error = ""
            self._set_state("idle")
            return

        # Không vứt bỏ PCM đã thu xong khi manual=True hoặc khi chỉ có cờ bận thoáng qua sau khi bé đã nói xong
        self._set_state("transcribing")
        cleaned_pcm = preprocess_pcm_for_stt(pcm, sample_rate=SAMPLE_RATE)
        try:
            allow_cloud = bool(self._allow_cloud_fn())
        except Exception:
            allow_cloud = False
        try:
            text = self._stt.transcribe_pcm(
                cleaned_pcm, sample_rate=SAMPLE_RATE, language=self._language, allow_cloud=allow_cloud
            )
        except TypeError:
            text = self._stt.transcribe_pcm(cleaned_pcm, sample_rate=SAMPLE_RATE, language=self._language)
        if not manual and text and _is_auto_noise_filler(text):
            text = ""
        if not text:
            stt_err = str(getattr(self._stt, "last_error", "") or "").strip()
            if stt_err:
                self._report_error(stt_err, manual=manual)
            elif manual and not self._stop.is_set():
                self._report_error("Chưa nhận dạng được lời nói rõ.", manual=True)
        else:
            self._report_error("", manual=manual)
        self._set_state("idle")
        if text and not self._stop.is_set():
            self._last_busy_at = monotonic()
            try:
                self._on_transcript(text)
            except Exception:
                pass

    def _run(self) -> None:
        wait_ready = getattr(self._stt, "wait_ready", None)
        while not self._stop.is_set():
            if self._is_busy_fn():
                self._last_busy_at = monotonic()
                sleep(0.1)
                continue

            if self._trigger.is_set():
                self._trigger.clear()
                self._listen_and_dispatch(manual=True)
                continue

            if self._auto_listen:
                if callable(wait_ready) and not wait_ready(0.0):
                    wait_ready(0.15)
                    continue
                if not self._in_echo_guard():
                    self._listen_and_dispatch(manual=False)
                    with self._state_lock:
                        errs = self._consecutive_errors
                    if errs > 0 and not self._stop.is_set():
                        backoff = min(5.0, 0.4 * (2 ** min(errs - 1, 4)))
                        self._stop.wait(timeout=backoff)
                else:
                    sleep(0.1)
                continue

            self._trigger.wait(timeout=0.15)

    def close(self) -> None:
        self._stop.set()
        self._trigger.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._set_state("idle")
