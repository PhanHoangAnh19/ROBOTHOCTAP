"""Giao tiếp Pi Camera Module 3 qua Picamera2 (RAM-only Q10, hỗ trợ A1 720p & A2 AfWindows/AfTrigger)."""

import os
import numpy as np


def _env_positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return default


class PiCameraCapture:
    """Expose Picamera2 frames through the monitor's capture interface with safe A2 autofocus."""

    def __init__(self, width: int | None = None, height: int | None = None):
        from picamera2 import Picamera2

        self.width = int(width) if width else _env_positive_int("ROBOT_PICAM_WIDTH", 640)
        self.height = int(height) if height else _env_positive_int("ROBOT_PICAM_HEIGHT", 480)
        self.camera = Picamera2()
        try:
            # Picamera2 RGB888 exposes BGR bytes, as expected by OpenCV.
            config = self.camera.create_video_configuration(
                main={"size": (self.width, self.height), "format": "RGB888"}
            )
            self.camera.configure(config)
            self.camera.start()
            # Bật Continuous AF (AfMode=2) nếu camera hỗ trợ (Pi Camera Module 3); camera không AF bỏ qua êm.
            try:
                if hasattr(self.camera, "set_controls"):
                    self.camera.set_controls({"AfMode": 2})
            except Exception:
                pass
        except BaseException:
            self.camera.close()
            raise
        self.opened = True

    def isOpened(self):
        return self.opened

    def focus_on_page(self, corners, frame_shape) -> bool:
        """
        Yêu cầu A2 [MUST]: Lấy nét tự động theo vùng trang vở (AfWindows) + kích hoạt AF trước khi chụp.
        An toàn tuyệt đối nếu camera không hỗ trợ AF (trả False, không bao giờ làm crash monitor).
        """
        if not self.opened or corners is None or not frame_shape or len(frame_shape) < 2:
            return False
        fh, fw = int(frame_shape[0]), int(frame_shape[1])
        if fh <= 0 or fw <= 0:
            return False

        pts = np.asarray(corners, dtype=np.float32).reshape(-1, 2)
        if pts.shape[0] < 3:
            return False

        x0 = float(np.clip(np.min(pts[:, 0]) / fw, 0.0, 0.98))
        y0 = float(np.clip(np.min(pts[:, 1]) / fh, 0.0, 0.98))
        x1 = float(np.clip(np.max(pts[:, 0]) / fw, x0 + 0.02, 1.0))
        y1 = float(np.clip(np.max(pts[:, 1]) / fh, y0 + 0.02, 1.0))

        props = getattr(self.camera, "camera_properties", None)
        scaler = props.get("ScalerCropMaximum") if isinstance(props, dict) else None
        if isinstance(scaler, (tuple, list)) and len(scaler) == 4:
            sx0, sy0, sw_max, sh_max = (int(v) for v in scaler)
        else:
            sx0, sy0, sw_max, sh_max = (0, 0, self.width, self.height)

        win_x = sx0 + int(round(x0 * sw_max))
        win_y = sy0 + int(round(y0 * sh_max))
        win_w = max(16, int(round((x1 - x0) * sw_max)))
        win_h = max(16, int(round((y1 - y0) * sh_max)))

        try:
            if hasattr(self.camera, "set_controls"):
                self.camera.set_controls({
                    "AfMode": 1,         # Auto (single-shot trigger)
                    "AfMetering": 1,     # Windows metering
                    "AfWindows": [(win_x, win_y, win_w, win_h)],
                })
            if hasattr(self.camera, "autofocus_cycle"):
                return bool(self.camera.autofocus_cycle())
            if hasattr(self.camera, "set_controls"):
                self.camera.set_controls({"AfTrigger": 0})
                return True
        except Exception:
            return False
        return False

    def trigger_autofocus(self) -> bool:
        """Kích hoạt lấy nét nhanh toàn khung trước khi chụp trang."""
        if not self.opened:
            return False
        try:
            if hasattr(self.camera, "autofocus_cycle"):
                return bool(self.camera.autofocus_cycle())
            if hasattr(self.camera, "set_controls"):
                self.camera.set_controls({"AfMode": 1, "AfTrigger": 0})
                return True
        except Exception:
            return False
        return False

    def read(self):
        if not self.opened:
            return False, None
        try:
            frame = self.camera.capture_array("main")
        except (RuntimeError, OSError) as exc:
            print(f"Lỗi đọc Pi Camera: {exc}", flush=True)
            return False, None
        if (frame is None or frame.size == 0 or frame.ndim != 3
                or frame.shape[2] != 3 or frame.dtype.name != "uint8"):
            return False, None
        return True, frame

    def release(self):
        if self.opened:
            self.opened = False
            try:
                self.camera.stop()
            except (RuntimeError, OSError) as exc:
                print(f"Lỗi dừng Pi Camera: {exc}", flush=True)
            finally:
                self.camera.close()
