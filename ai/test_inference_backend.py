"""Kiểm thử A4 (tách lớp suy luận CPU/Hailo) và A5 (cấu hình camera thứ 2)."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ai.detectors.inference_backend import (
    CpuMediaPipeFaceBackend,
    CpuMediaPipePoseBackend,
    HailoFaceBackend,
    HailoPoseBackend,
    create_face_backend,
    create_pose_backend,
    describe_inference_runtime,
    get_inference_backend_name,
)
from ai.utils.pi_camera import (
    PiCameraCapture,
    load_camera_config,
    open_camera_source,
    open_secondary_camera,
)


def test_inference_backend_defaults_to_cpu_and_ignores_unknown_env(monkeypatch):
    monkeypatch.delenv("AI_INFERENCE_BACKEND", raising=False)
    assert get_inference_backend_name() == "cpu"
    monkeypatch.setenv("AI_INFERENCE_BACKEND", "HAILO")
    assert get_inference_backend_name() == "hailo"
    monkeypatch.setenv("AI_INFERENCE_BACKEND", "invalid_engine")
    assert get_inference_backend_name() == "cpu"


def test_hailo_backend_falls_back_gracefully_to_cpu_when_hardware_absent(monkeypatch):
    monkeypatch.setenv("AI_INFERENCE_BACKEND", "hailo")
    monkeypatch.delenv("AI_HAILO_POSE_HEF", raising=False)
    monkeypatch.delenv("AI_HAILO_FACE_HEF", raising=False)

    fake_pose = CpuMediaPipePoseBackend(Mock())
    fake_face = CpuMediaPipeFaceBackend(Mock())
    captured_face_kwargs = {}

    def fake_face_from_path(cls, p, **kwargs):
        captured_face_kwargs.update(kwargs)
        return fake_face

    monkeypatch.setattr(CpuMediaPipePoseBackend, "from_model_path", classmethod(lambda cls, p, **kw: fake_pose))
    monkeypatch.setattr(CpuMediaPipeFaceBackend, "from_model_path", classmethod(fake_face_from_path))

    pose = create_pose_backend("pose.task")
    face = create_face_backend("face.task")
    assert pose is fake_pose and pose.backend_name == "cpu_mediapipe"
    assert face is fake_face and face.backend_name == "cpu_mediapipe"
    assert captured_face_kwargs.get("output_face_blendshapes") is True


def test_hailo_backend_raises_when_fallback_disabled(monkeypatch):
    monkeypatch.setenv("AI_INFERENCE_BACKEND", "hailo")
    monkeypatch.setenv("AI_INFERENCE_FALLBACK", "0")
    monkeypatch.delenv("AI_HAILO_POSE_HEF", raising=False)

    with pytest.raises(RuntimeError, match="hef"):
        create_pose_backend("pose.task")


def test_hailo_backend_loads_and_closes_when_mock_sdk_and_hef_present(monkeypatch, tmp_path):
    hef_file = tmp_path / "pose.hef"
    hef_file.write_bytes(b"HEF-MOCK")

    vdevice = Mock()
    vdevice.infer_pose.return_value = SimpleNamespace(pose_landmarks=[[1, 2, 3]])
    vdevice.infer_face.return_value = SimpleNamespace(face_landmarks=[[4, 5, 6]])
    fake_hailo = SimpleNamespace(HEF=lambda path: f"HEF:{path}", VDevice=lambda: vdevice)
    monkeypatch.setitem(sys.modules, "hailo_platform", fake_hailo)

    pose = create_pose_backend("unused.task", backend="hailo", hef_path=str(hef_file), allow_fallback=False)
    face = create_face_backend("unused.task", backend="hailo", hef_path=str(hef_file), allow_fallback=False)
    assert isinstance(pose, HailoPoseBackend) and pose.backend_name == "hailo_npu"
    assert isinstance(face, HailoFaceBackend) and face.backend_name == "hailo_npu"
    assert pose.detect("img").pose_landmarks == [[1, 2, 3]]
    assert face.detect("img").face_landmarks == [[4, 5, 6]]
    pose.close()
    face.close()
    assert vdevice.release.call_count == 2
    with pytest.raises(RuntimeError):
        pose.detect("img")


def test_describe_inference_runtime_reads_env(monkeypatch):
    monkeypatch.setenv("AI_INFERENCE_BACKEND", "hailo")
    monkeypatch.setenv("AI_HAILO_POSE_HEF", "/models/pose.hef")
    info = describe_inference_runtime()
    assert info["requested_backend"] == "hailo"
    assert info["hailo_pose_hef"] == "/models/pose.hef"
    assert info["allow_cpu_fallback"] is True


def test_pi_camera_supports_secondary_camera_num_and_keeps_zero_arg_default(monkeypatch):
    calls = []
    device = Mock()

    def fake_picamera2(*args):
        calls.append(args)
        return device

    monkeypatch.setitem(sys.modules, "picamera2", SimpleNamespace(Picamera2=fake_picamera2))
    cap0 = PiCameraCapture(camera_num=0)
    cap1 = PiCameraCapture(camera_num=1)
    assert cap0.camera_num == 0 and cap1.camera_num == 1
    assert calls == [(), (1,)]
    cap0.release()
    cap1.release()


def test_load_camera_config_and_open_secondary_camera(monkeypatch):
    monkeypatch.setenv("AI_CAMERA_INDEX", "0")
    monkeypatch.delenv("AI_SECONDARY_CAMERA_INDEX", raising=False)
    cfg_single = load_camera_config()
    assert cfg_single.primary_index == 0
    assert cfg_single.secondary_index is None
    assert open_secondary_camera(cfg_single) is None

    # Trùng camera index trên cùng mode -> tự vô hiệu hóa camera phụ để không đụng thiết bị
    monkeypatch.setenv("AI_SECONDARY_CAMERA_INDEX", "0")
    assert load_camera_config().secondary_index is None

    # Camera thứ 2 hợp lệ -> mở qua cv2_module và cấu hình HD 1280x720
    monkeypatch.setenv("AI_SECONDARY_CAMERA_INDEX", "2")
    monkeypatch.setenv("AI_SECONDARY_CAMERA_MODE", "webcam")
    cfg_dual = load_camera_config()
    assert cfg_dual.secondary_index == 2

    fake_cap = Mock()
    fake_cap.isOpened.return_value = True
    fake_cv2 = SimpleNamespace(
        VideoCapture=Mock(return_value=fake_cap),
        CAP_PROP_FRAME_WIDTH=3,
        CAP_PROP_FRAME_HEIGHT=4,
    )
    opened = open_secondary_camera(cfg_dual, cv2_module=fake_cv2)
    assert opened is fake_cap
    fake_cv2.VideoCapture.assert_called_once_with(2)

    # open_camera_source với webcam index bất kỳ
    opened_primary = open_camera_source("webcam", 1, width=640, height=480, cv2_module=fake_cv2)
    assert opened_primary is fake_cap
