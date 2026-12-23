#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
venv="$repo_dir/.venv-pi5"

if [[ "$(uname -m)" != aarch64 ]] || ! /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'; then
    echo "Dùng Raspberry Pi OS Bookworm 64-bit với Python 3.11 của hệ thống." >&2
    exit 1
fi

sudo apt-get update
sudo apt-get install -y \
    python3-venv python3-picamera2 \
    libgl1 libglib2.0-0 \
    ffmpeg espeak-ng alsa-utils pulseaudio-utils libportaudio2

/usr/bin/python3 -m venv --system-site-packages "$venv"
"$venv/bin/python" -m pip install --upgrade pip
"$venv/bin/python" -m pip install --only-binary=:all: -r "$repo_dir/ai/requirements-pi5.txt"

# Cài thêm bộ giọng nói offline VieNeu-TTS v3nano (6 giọng thật, 0 Piper) và STT offline siêu nhanh Zipformer-VI + dự phòng Faster-Whisper.
# Nếu mạng yếu hoặc thiếu wheel tạm thời thì báo cảnh báo nhưng vẫn giữ camera/pose/LLM hoạt động.
"$venv/bin/python" -m pip install "vieneu>=3.8,<4" "sherpa-onnx>=1.12,<3" "huggingface_hub>=0.24,<2" "faster-whisper>=1.1,<2" || \
    echo "[WARN] Không cài được vieneu/sherpa-onnx/faster-whisper tự động; cài lại sau khi có mạng." >&2

# Nạp trước model STT offline tiếng Việt Zipformer-VI INT8 (~74 MB, chạy ~0.2-0.4s trên Pi 5).
"$venv/bin/python" - <<'PY' || echo "[WARN] Bỏ qua pre-cache model Zipformer-VI/Whisper." >&2
try:
    from huggingface_hub import snapshot_download
    snapshot_download(
        "csukuangfj/sherpa-onnx-zipformer-vi-int8-2025-04-20",
        allow_patterns=["*.onnx", "tokens.txt", "bpe.model"],
    )
    print("Đã tải sẵn Zipformer-VI INT8 (~74 MB) siêu nhanh cho Pi 5.")
except Exception as exc:
    print(f"[WARN] Chưa tải sẵn Zipformer-VI: {exc}")
PY

cd "$repo_dir"
timeout 20s "$venv/bin/python" - <<'PY'
import cv2
import mediapipe
from ai.utils.pi_camera import PiCameraCapture

print(f"OpenCV {cv2.__version__}, MediaPipe {mediapipe.__version__}", flush=True)
camera = PiCameraCapture(width=1280, height=720)
try:
    ok, frame = camera.read()
    if not ok or frame.shape != (720, 1280, 3):
        raise SystemExit("Không đọc được khung Pi Camera 1280×720 BGR (A1)")
    print("Pi Camera đọc được khung 1280×720 (720p chuẩn A1) trong RAM.")
finally:
    camera.release()
PY

printf 'Cài xong Pi 5! Chạy tự động 100%% không bàn phím bằng:\n  %s/bin/python ai/main_monitor.py --pi-auto --camera picamera2 --log-metrics\n' "$venv"
