"""Giao tiếp Pi Camera Module 3 qua Picamera2 (RAM-only Q10, hỗ trợ A1 720p, A2 AfWindows/AfTrigger & A5 camera thứ 2)."""

from dataclasses import dataclass
import os
import numpy as np


def _env_positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return default


def _env_non_negative_int(name: str, default: int | None) -> int | None:
    raw = os.getenv(name, "").strip()
    if raw.isdigit():
        return int(raw)
    return default


@dataclass(frozen=True)
class CameraConfig:
    """A5 [Could]: Cấu hình camera chính và camera phụ (tùy chọn, mặc định tắt camera thứ 2)."""

    primary_mode: str = "webcam"
    primary_index: int = 0
    secondary_mode: str = "webcam"
    secondary_index: int | None = None


def load_camera_config(
    primary_mode: str | None = None,
    primary_index: int | None = None,
    secondary_mode: str | None = None,
    secondary_index: int | None = None,
) -> CameraConfig:
    """Đọc cấu hình camera từ tham số CLI hoặc biến môi trường (tách khỏi code — G3/A5)."""
    p_mode = (primary_mode or os.getenv("AI_CAMERA_MODE", "webcam")).strip().lower()
    if p_mode not in ("webcam", "picamera2"):
        p_mode = "webcam"
    p_idx = int(primary_index) if primary_index is not None else (_env_non_negative_int("AI_CAMERA_INDEX", 0) or 0)
    if p_idx < 0:
        p_idx = 0

    s_mode = (secondary_mode or os.getenv("AI_SECONDARY_CAMERA_MODE", p_mode)).strip().lower()
    if s_mode not in ("webcam", "picamera2"):
        s_mode = p_mode
    if secondary_index is not None:
        s_idx = int(secondary_index) if int(secondary_index) >= 0 else None
    else:
        s_idx = _env_non_negative_int("AI_SECONDARY_CAMERA_INDEX", None)
    if s_idx is not None and s_mode == p_mode and s_idx == p_idx:
        s_idx = None  # Tránh mở trùng cùng một thiết bị camera với luồng chính.

    return CameraConfig(
        primary_mode=p_mode,
        primary_index=p_idx,
        secondary_mode=s_mode,
        secondary_index=s_idx,
    )


class PiCameraCapture:
    """Expose Picamera2 frames through the monitor's capture interface with safe A2 autofocus."""

    def __init__(self, width: int | None = None, height: int | None = None, camera_num: int | None = None):
        from picamera2 import Picamera2

        self.width = int(width) if width else _env_positive_int("ROBOT_PICAM_WIDTH", 640)
        self.height = int(height) if height else _env_positive_int("ROBOT_PICAM_HEIGHT", 480)
        resolved_num = int(camera_num) if camera_num is not None else (_env_non_negative_int("AI_CAMERA_INDEX", 0) or 0)
        self.camera_num = max(0, resolved_num)
        # Giữ nguyên lời gọi Picamera2() không tham số khi camera_num == 0 để tương thích 100% test & driver cũ.
        self.camera = Picamera2() if self.camera_num == 0 else Picamera2(self.camera_num)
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


def open_camera_source(
    camera_mode: str = "webcam",
    camera_index: int = 0,
    *,
    width: int | None = None,
    height: int | None = None,
    cv2_module=None,
):
    """Mở nguồn camera theo cấu hình (`webcam` hoặc `picamera2`, chỉ đọc RAM — Q10)."""
    mode = (camera_mode or "webcam").strip().lower()
    idx = max(0, int(camera_index))
    if mode == "picamera2":
        return PiCameraCapture(width=width, height=height, camera_num=idx)
    if cv2_module is None:
        import cv2 as cv2_module
    cap = cv2_module.VideoCapture(idx)
    if cap is not None and cap.isOpened() and width and height:
        try:
            cap.set(cv2_module.CAP_PROP_FRAME_WIDTH, int(width))
            cap.set(cv2_module.CAP_PROP_FRAME_HEIGHT, int(height))
        except (AttributeError, Exception):
            pass
    return cap


def open_secondary_camera(config: CameraConfig | None = None, *, cv2_module=None):
    """A5 [Could]: Mở camera thứ 2 (vd. camera chiếu thẳng trang vở) nếu được cấu hình; tắt hoặc lỗi thì trả None."""
    cfg = config or load_camera_config()
    if cfg.secondary_index is None:
        return None
    try:
        cap = open_camera_source(
            cfg.secondary_mode,
            cfg.secondary_index,
            width=1280,
            height=720,
            cv2_module=cv2_module,
        )
        if cap is None or not cap.isOpened():
            if cap is not None and hasattr(cap, "release"):
                cap.release()
            return None
        return cap
    except (ImportError, RuntimeError, OSError):
        return None
