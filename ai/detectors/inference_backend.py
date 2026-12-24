"""A4 [Should]: Lớp trừu tượng suy luận Pose/Face để tách biệt CPU (MediaPipe) và Hailo AI HAT+.

Mục tiêu:
- Tách hoàn toàn logic điều phối (main_monitor, privacy_gate) khỏi engine suy luận cụ thể.
- Mặc định dùng CPU MediaPipe (`AI_INFERENCE_BACKEND=cpu`) tương thích 100% với giao diện
  `.detect(mp_image)` / `.close()` hiện tại.
- Khi có bo tăng tốc Raspberry Pi AI HAT+ (`AI_INFERENCE_BACKEND=hailo` + tệp `.hef`),
  nạp qua `hailo_platform`; nếu thiếu phần cứng/SDK/tệp `.hef`, tự suy giảm êm về CPU
  (trừ khi tắt `AI_INFERENCE_FALLBACK=0`).
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Any


SUPPORTED_BACKENDS = ("cpu", "hailo")


def get_inference_backend_name(override: str | None = None) -> str:
    """Đọc cấu hình backend suy luận (`cpu` hoặc `hailo`), mặc định an toàn `cpu`."""
    raw = (override if override is not None else os.getenv("AI_INFERENCE_BACKEND", "cpu")).strip().lower()
    if raw in SUPPORTED_BACKENDS:
        return raw
    return "cpu"


def _allow_cpu_fallback(override: bool | None = None) -> bool:
    if override is not None:
        return bool(override)
    return os.getenv("AI_INFERENCE_FALLBACK", "1").strip().lower() not in ("0", "false", "no", "off")


class PoseInferenceBackend(ABC):
    """Giao diện chuẩn cho bộ ước lượng tư thế (drop-in cho MediaPipe PoseLandmarker)."""

    backend_name: str = "abstract"

    @abstractmethod
    def detect(self, image: Any) -> Any:
        """Nhận `mp.Image` (hoặc khung ảnh) và trả về đối tượng có thuộc tính `.pose_landmarks`."""

    @abstractmethod
    def close(self) -> None:
        """Giải phóng tài nguyên suy luận (CPU/NPU)."""


class FaceInferenceBackend(ABC):
    """Giao diện chuẩn cho bộ nhận diện mốc khuôn mặt/mắt (drop-in cho MediaPipe FaceLandmarker)."""

    backend_name: str = "abstract"

    @abstractmethod
    def detect(self, image: Any) -> Any:
        """Nhận `mp.Image` (hoặc khung ảnh) và trả về đối tượng có thuộc tính `.face_landmarks`."""

    @abstractmethod
    def close(self) -> None:
        """Giải phóng tài nguyên suy luận (CPU/NPU)."""


class CpuMediaPipePoseBackend(PoseInferenceBackend):
    """Triển khai Pose trên CPU dùng MediaPipe PoseLandmarker."""

    backend_name = "cpu_mediapipe"

    def __init__(self, detector: Any):
        self._detector = detector

    @classmethod
    def from_model_path(
        cls,
        model_path: str,
        *,
        num_poses: int = 1,
        min_pose_detection_confidence: float = 0.5,
        min_pose_presence_confidence: float = 0.5,
        min_tracking_confidence: float = 0.5,
    ) -> "CpuMediaPipePoseBackend":
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Thiếu tệp model Pose: {model_path}")
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision as mp_vision

        options = mp_vision.PoseLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=model_path),
            running_mode=mp_vision.RunningMode.IMAGE,
            num_poses=num_poses,
            min_pose_detection_confidence=min_pose_detection_confidence,
            min_pose_presence_confidence=min_pose_presence_confidence,
            min_tracking_confidence=min_tracking_confidence,
        )
        return cls(mp_vision.PoseLandmarker.create_from_options(options))

    def detect(self, image: Any) -> Any:
        return self._detector.detect(image)

    def close(self) -> None:
        if self._detector is not None and hasattr(self._detector, "close"):
            self._detector.close()


class CpuMediaPipeFaceBackend(FaceInferenceBackend):
    """Triển khai Face/Eye Landmarker trên CPU dùng MediaPipe FaceLandmarker."""

    backend_name = "cpu_mediapipe"

    def __init__(self, detector: Any):
        self._detector = detector

    @classmethod
    def from_model_path(
        cls,
        model_path: str,
        *,
        num_faces: int = 1,
        output_face_blendshapes: bool = True,
        min_face_detection_confidence: float = 0.5,
        min_face_presence_confidence: float = 0.5,
        min_tracking_confidence: float = 0.5,
    ) -> "CpuMediaPipeFaceBackend":
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Thiếu tệp model Face: {model_path}")
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision as mp_vision

        options = mp_vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=model_path),
            running_mode=mp_vision.RunningMode.IMAGE,
            num_faces=num_faces,
            output_face_blendshapes=output_face_blendshapes,
            min_face_detection_confidence=min_face_detection_confidence,
            min_face_presence_confidence=min_face_presence_confidence,
            min_tracking_confidence=min_tracking_confidence,
        )
        return cls(mp_vision.FaceLandmarker.create_from_options(options))

    def detect(self, image: Any) -> Any:
        return self._detector.detect(image)

    def close(self) -> None:
        if self._detector is not None and hasattr(self._detector, "close"):
            self._detector.close()


def _load_hailo_runtime(hef_path: str):
    """Nạp HailoRT (`hailo_platform`) và kiểm tra tệp `.hef` trước khi khởi tạo NPU."""
    cleaned = (hef_path or "").strip()
    if not cleaned:
        raise RuntimeError("Chưa cấu hình đường dẫn tệp .hef cho Hailo (AI_HAILO_POSE_HEF / AI_HAILO_FACE_HEF).")
    if not os.path.exists(cleaned):
        raise FileNotFoundError(f"Không tìm thấy tệp model Hailo HEF: {cleaned}")
    try:
        import hailo_platform  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Chưa cài gói hailo_platform / phần cứng Raspberry Pi AI HAT+ chưa sẵn sàng."
        ) from exc
    hef = hailo_platform.HEF(cleaned)
    vdevice = hailo_platform.VDevice()
    return hailo_platform, hef, vdevice


class HailoPoseBackend(PoseInferenceBackend):
    """Adapter suy luận Pose trên NPU Hailo-8/8L (Raspberry Pi AI HAT+)."""

    backend_name = "hailo_npu"

    def __init__(self, hef_path: str):
        self.hef_path = hef_path
        self._hailo, self._hef, self._vdevice = _load_hailo_runtime(hef_path)
        self._closed = False

    def detect(self, image: Any) -> Any:
        if self._closed:
            raise RuntimeError("HailoPoseBackend đã đóng.")
        if hasattr(self._vdevice, "infer_pose"):
            return self._vdevice.infer_pose(self._hef, image)
        raise NotImplementedError(
            "Driver Hailo VDevice hiện tại chưa cung cấp pipeline hậu xử lý keypoint Pose; "
            "cần gắn hậu xử lý theo kiến trúc HEF cụ thể (vd. YOLOv8-Pose/MoveNet HEF)."
        )

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            if hasattr(self._vdevice, "release"):
                self._vdevice.release()
            elif hasattr(self._vdevice, "close"):
                self._vdevice.close()


class HailoFaceBackend(FaceInferenceBackend):
    """Adapter suy luận Face Landmarks trên NPU Hailo-8/8L (Raspberry Pi AI HAT+)."""

    backend_name = "hailo_npu"

    def __init__(self, hef_path: str):
        self.hef_path = hef_path
        self._hailo, self._hef, self._vdevice = _load_hailo_runtime(hef_path)
        self._closed = False

    def detect(self, image: Any) -> Any:
        if self._closed:
            raise RuntimeError("HailoFaceBackend đã đóng.")
        if hasattr(self._vdevice, "infer_face"):
            return self._vdevice.infer_face(self._hef, image)
        raise NotImplementedError(
            "Driver Hailo VDevice hiện tại chưa cung cấp pipeline hậu xử lý Face Landmarks; "
            "cần gắn hậu xử lý theo kiến trúc HEF cụ thể."
        )

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            if hasattr(self._vdevice, "release"):
                self._vdevice.release()
            elif hasattr(self._vdevice, "close"):
                self._vdevice.close()


def create_pose_backend(
    model_path: str,
    *,
    backend: str | None = None,
    hef_path: str | None = None,
    allow_fallback: bool | None = None,
) -> PoseInferenceBackend:
    """Khởi tạo Pose backend theo cấu hình `AI_INFERENCE_BACKEND` (tự fallback CPU nếu Hailo chưa có)."""
    selected = get_inference_backend_name(backend)
    fallback = _allow_cpu_fallback(allow_fallback)
    if selected == "hailo":
        resolved_hef = hef_path if hef_path is not None else os.getenv("AI_HAILO_POSE_HEF", "")
        try:
            return HailoPoseBackend(resolved_hef)
        except Exception as exc:
            if not fallback:
                raise
            print(f"⚠️ Hailo Pose chưa sẵn sàng ({exc}) → tự chuyển về CPU MediaPipe.", flush=True)
    return CpuMediaPipePoseBackend.from_model_path(model_path)


def create_face_backend(
    model_path: str,
    *,
    backend: str | None = None,
    hef_path: str | None = None,
    allow_fallback: bool | None = None,
    output_face_blendshapes: bool = True,
) -> FaceInferenceBackend:
    """Khởi tạo Face backend theo cấu hình `AI_INFERENCE_BACKEND` (tự fallback CPU nếu Hailo chưa có)."""
    selected = get_inference_backend_name(backend)
    fallback = _allow_cpu_fallback(allow_fallback)
    if selected == "hailo":
        resolved_hef = hef_path if hef_path is not None else os.getenv("AI_HAILO_FACE_HEF", "")
        try:
            return HailoFaceBackend(resolved_hef)
        except Exception as exc:
            if not fallback:
                raise
            print(f"⚠️ Hailo Face chưa sẵn sàng ({exc}) → tự chuyển về CPU MediaPipe.", flush=True)
    return CpuMediaPipeFaceBackend.from_model_path(
        model_path,
        output_face_blendshapes=output_face_blendshapes,
    )


def describe_inference_runtime(backend: str | None = None) -> dict[str, Any]:
    """Trả về thông tin cấu hình suy luận hiện tại phục vụ log khởi động và kiểm thử."""
    return {
        "requested_backend": get_inference_backend_name(backend),
        "allow_cpu_fallback": _allow_cpu_fallback(),
        "hailo_pose_hef": os.getenv("AI_HAILO_POSE_HEF", "").strip() or None,
        "hailo_face_hef": os.getenv("AI_HAILO_FACE_HEF", "").strip() or None,
    }
