"""Kiểm thử Bước 4: chế độ --pi-auto/--robot-auto, Pi Camera 5 (A1/A2) và deploy Pi 5.

Bao gồm:
- PiCameraCapture: A1 cấu hình 720p, A2 focus_on_page (AfWindows/AfTrigger) an toàn,
  RAM-only Q10 (không ghi ảnh/audio ra đĩa).
- CLI main_monitor.py: --pi-auto/--robot-auto bật đủ chế độ 0 bàn phím và giữ hotkey.
- deploy/robothoctap.service, deploy/pi_setup.sh, ai/requirements-pi5.txt, ai/run_full_test.py.
- Quét tĩnh quy tắc G1 (0 ảnh ghi đĩa), G2 (không nhận diện danh tính),
  G5 (không rò nguyên văn lời trẻ/không log ảnh), Q10 (RAM-only).
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import inspect
import re
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from ai.utils.pi_camera import PiCameraCapture

AI_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = AI_DIR.parent
DEPLOY_DIR = PROJECT_ROOT / "deploy"
SERVICE_FILE = DEPLOY_DIR / "robothoctap.service"
SETUP_FILE = DEPLOY_DIR / "pi_setup.sh"
REQUIREMENTS_FILE = AI_DIR / "requirements-pi5.txt"


# ──────────────────────────────────────────────
# A1/A2: PiCameraCapture
# ──────────────────────────────────────────────


def _patch_picam(monkeypatch, device):
    monkeypatch.setitem(sys.modules, "picamera2", SimpleNamespace(Picamera2=lambda: device))


class _FakeCameraNoAF:
    """Camera giả không hỗ trợ autofocus_cycle (chỉ có set_controls/AfTrigger)."""

    def __init__(self, frame=None):
        self.frame = frame if frame is not None else np.zeros((480, 640, 3), dtype=np.uint8)
        self.controls = []
        self.config = None
        self.configured = None
        self.started = False
        self.stopped = False
        self.closed = False

    def create_video_configuration(self, main=None):
        self.config = main
        return {"main": main}

    def configure(self, config):
        self.configured = config

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True

    def set_controls(self, controls):
        self.controls.append(dict(controls))

    def capture_array(self, _name):
        return self.frame


def test_a1_picamera_defaults_to_640x480_and_enables_continuous_af(monkeypatch):
    monkeypatch.delenv("ROBOT_PICAM_WIDTH", raising=False)
    monkeypatch.delenv("ROBOT_PICAM_HEIGHT", raising=False)
    device = Mock()
    device.capture_array.return_value = np.zeros((480, 640, 3), dtype=np.uint8)
    _patch_picam(monkeypatch, device)

    capture = PiCameraCapture()

    assert (capture.width, capture.height) == (640, 480)
    device.create_video_configuration.assert_called_once_with(
        main={"size": (640, 480), "format": "RGB888"}
    )
    device.set_controls.assert_any_call({"AfMode": 2})
    assert capture.isOpened()
    capture.release()
    device.stop.assert_called_once()
    device.close.assert_called_once()


def test_a1_picamera_env_configures_720p_for_pi5(monkeypatch):
    monkeypatch.setenv("ROBOT_PICAM_WIDTH", "1280")
    monkeypatch.setenv("ROBOT_PICAM_HEIGHT", "720")
    device = Mock()
    _patch_picam(monkeypatch, device)

    capture = PiCameraCapture()

    assert (capture.width, capture.height) == (1280, 720)
    device.create_video_configuration.assert_called_once_with(
        main={"size": (1280, 720), "format": "RGB888"}
    )
    capture.release()


def test_a1_picamera_explicit_size_overrides_invalid_env(monkeypatch):
    monkeypatch.setenv("ROBOT_PICAM_WIDTH", "abc")
    monkeypatch.setenv("ROBOT_PICAM_HEIGHT", "-10")
    device = Mock()
    _patch_picam(monkeypatch, device)

    explicit = PiCameraCapture(1280, 720)
    assert (explicit.width, explicit.height) == (1280, 720)
    explicit.release()

    device2 = Mock()
    _patch_picam(monkeypatch, device2)
    fallback = PiCameraCapture()
    assert (fallback.width, fallback.height) == (640, 480)
    fallback.release()


def test_a2_focus_on_page_sets_af_windows_and_triggers_cycle(monkeypatch):
    device = Mock()
    device.camera_properties = {}
    device.autofocus_cycle.return_value = True
    _patch_picam(monkeypatch, device)
    capture = PiCameraCapture(640, 480)

    corners = np.array([[128, 96], [512, 96], [512, 384], [128, 384]], dtype=np.float32)
    ok = capture.focus_on_page(corners, (480, 640, 3))

    assert ok is True
    device.set_controls.assert_any_call({
        "AfMode": 1,
        "AfMetering": 1,
        "AfWindows": [(128, 96, 384, 288)],
    })
    device.autofocus_cycle.assert_called_once()
    device.capture_file.assert_not_called()
    capture.release()


def test_a2_focus_on_page_maps_bbox_to_scaler_crop_maximum(monkeypatch):
    device = Mock()
    device.camera_properties = {"ScalerCropMaximum": (8, 16, 2000, 1125)}
    device.autofocus_cycle.return_value = True
    _patch_picam(monkeypatch, device)
    capture = PiCameraCapture(640, 480)

    corners = np.array([[128, 96], [512, 96], [512, 384], [128, 384]], dtype=np.float32)
    assert capture.focus_on_page(corners, (480, 640, 3)) is True

    device.set_controls.assert_any_call({
        "AfMode": 1,
        "AfMetering": 1,
        "AfWindows": [(408, 241, 1200, 675)],
    })
    capture.release()


def test_a2_focus_on_page_clamps_out_of_frame_corners_and_min_window(monkeypatch):
    device = Mock()
    device.camera_properties = {}
    device.autofocus_cycle.return_value = True
    _patch_picam(monkeypatch, device)
    capture = PiCameraCapture(640, 480)

    corners = np.array([[-100, -100], [1000, 900], [500, 900]], dtype=np.float32)
    assert capture.focus_on_page(corners, (480, 640, 3)) is True
    device.set_controls.assert_any_call({
        "AfMode": 1,
        "AfMetering": 1,
        "AfWindows": [(0, 0, 640, 480)],
    })

    device.reset_mock()
    device.autofocus_cycle.return_value = True
    tiny = np.array([[100, 100], [100, 100], [100, 100]], dtype=np.float32)
    assert capture.focus_on_page(tiny, (480, 640, 3)) is True
    window = device.set_controls.call_args.args[0]["AfWindows"][0]
    assert window[2] >= 16 and window[3] >= 16
    capture.release()


def test_a2_focus_on_page_rejects_invalid_inputs_without_touching_camera(monkeypatch):
    device = _FakeCameraNoAF()
    _patch_picam(monkeypatch, device)
    capture = PiCameraCapture()

    corners = np.array([[100, 100], [300, 100], [300, 300], [100, 300]], dtype=np.float32)
    assert capture.focus_on_page(None, (480, 640, 3)) is False
    assert capture.focus_on_page(corners, None) is False
    assert capture.focus_on_page(corners, ()) is False
    assert capture.focus_on_page(np.array([[1, 2], [3, 4]]), (480, 640, 3)) is False
    capture.release()
    assert capture.focus_on_page(corners, (480, 640, 3)) is False
    assert all("AfWindows" not in controls for controls in device.controls)


def test_a2_focus_uses_af_trigger_fallback_without_autofocus_cycle(monkeypatch):
    device = _FakeCameraNoAF()
    _patch_picam(monkeypatch, device)
    capture = PiCameraCapture()

    corners = np.array([[128, 96], [512, 96], [512, 384], [128, 384]], dtype=np.float32)
    assert capture.focus_on_page(corners, (480, 640, 3)) is True
    assert device.controls[-1] == {"AfTrigger": 0}
    assert any("AfWindows" in controls for controls in device.controls)

    assert capture.trigger_autofocus() is True
    assert device.controls[-1] == {"AfMode": 1, "AfTrigger": 0}
    capture.release()
    assert capture.trigger_autofocus() is False


def test_a2_focus_errors_never_crash_monitor(monkeypatch):
    class _BrokenAF(_FakeCameraNoAF):
        def set_controls(self, controls):
            if "AfWindows" in controls or "AfTrigger" in controls:
                raise RuntimeError("AF not supported")
            super().set_controls(controls)

    device = _BrokenAF()
    _patch_picam(monkeypatch, device)
    capture = PiCameraCapture()

    corners = np.array([[128, 96], [512, 96], [512, 384], [128, 384]], dtype=np.float32)
    assert capture.focus_on_page(corners, (480, 640, 3)) is False
    assert capture.trigger_autofocus() is False
    assert capture.isOpened()
    capture.release()


def test_a2_autofocus_cycle_false_is_reported_and_camera_without_controls_still_opens(monkeypatch):
    device = Mock()
    device.camera_properties = {}
    device.autofocus_cycle.return_value = False
    _patch_picam(monkeypatch, device)
    capture = PiCameraCapture()
    corners = np.array([[128, 96], [512, 96], [512, 384], [128, 384]], dtype=np.float32)
    assert capture.focus_on_page(corners, (480, 640, 3)) is False
    capture.release()

    class _MinimalCamera:
        def __init__(self):
            self.closed = False
            self.started = False

        def create_video_configuration(self, main=None):
            return {}

        def configure(self, _config):
            pass

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True

        def close(self):
            self.closed = True

    minimal = _MinimalCamera()
    _patch_picam(monkeypatch, minimal)
    capture2 = PiCameraCapture()
    assert capture2.isOpened()
    assert capture2.focus_on_page(corners, (480, 640, 3)) is False
    assert capture2.trigger_autofocus() is False
    capture2.release()
    assert minimal.closed is True


def test_a1_a2_capture_is_ram_only_q10(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    frame = np.full((480, 640, 3), 42, dtype=np.uint8)
    device = Mock()
    device.camera_properties = {}
    device.autofocus_cycle.return_value = True
    device.capture_array.return_value = frame
    _patch_picam(monkeypatch, device)
    capture = PiCameraCapture()

    corners = np.array([[128, 96], [512, 96], [512, 384], [128, 384]], dtype=np.float32)
    assert capture.focus_on_page(corners, frame.shape) is True
    ok, image = capture.read()
    ok2, image2 = capture.read()
    capture.release()

    assert ok and ok2 and image is frame and image2 is frame
    device.capture_file.assert_not_called()
    assert list(tmp_path.rglob("*")) == []


# ──────────────────────────────────────────────
# CLI --pi-auto / --robot-auto của main_monitor.py
# ──────────────────────────────────────────────


def _run_monitor_cli(monkeypatch, argv):
    """Chạy đúng khối `if __name__ == "__main__":` của main_monitor với run_monitor giả."""
    from ai import main_monitor as monitor

    source = Path(monitor.__file__).read_text(encoding="utf-8")
    marker = 'if __name__ == "__main__":'
    assert marker in source, "Không tìm thấy khối CLI trong main_monitor.py"
    block = textwrap.dedent(source.split(marker, 1)[1])

    captured = {}

    def fake_run_monitor(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs

    namespace = {
        "argparse": argparse,
        "run_monitor": fake_run_monitor,
        "DEFAULT_PAGE_QUESTION": monitor.DEFAULT_PAGE_QUESTION,
    }
    monkeypatch.setattr(sys, "argv", ["ai/main_monitor.py", *argv])
    exec(compile(block, monitor.__file__, "exec"), namespace)
    return captured


@pytest.mark.parametrize("flag", ["--pi-auto", "--robot-auto"])
def test_cli_pi_auto_enables_full_hands_free_stack(monkeypatch, flag):
    captured = _run_monitor_cli(monkeypatch, [flag])
    kw = captured["kwargs"]

    assert captured["args"] == ()
    assert kw["enable_pose"] is True
    assert kw["enable_attention"] is True
    assert kw["enable_gate"] is True
    assert kw["pi_auto"] is True
    assert kw["camera"] == "picamera2"
    assert kw["hands_free"] is True
    assert kw["mic_enabled"] is True
    assert kw["mic_auto"] is True
    assert kw["auto_read_letter"] is True
    assert kw["enable_tts"] is True
    assert kw["save_samples"] is False
    assert kw["log_metrics"] is False


def test_cli_pi_auto_allows_explicit_camera_webcam_and_no_tts_override(monkeypatch):
    captured = _run_monitor_cli(
        monkeypatch, ["--pi-auto", "--camera", "webcam", "--no-tts", "--save-samples"]
    )
    kw = captured["kwargs"]
    assert kw["camera"] == "webcam"
    assert kw["enable_tts"] is False
    assert kw["save_samples"] is True
    assert kw["pi_auto"] is True
    assert kw["hands_free"] is True


@pytest.mark.parametrize("other", ["--pose", "--attention", "--gate", "--all"])
@pytest.mark.parametrize("flag", ["--pi-auto", "--robot-auto"])
def test_cli_pi_auto_is_mutually_exclusive_with_single_mode_flags(monkeypatch, flag, other):
    with pytest.raises(SystemExit) as exc:
        _run_monitor_cli(monkeypatch, [flag, other])
    assert exc.value.code == 2


def test_cli_laptop_default_mode_unchanged(monkeypatch):
    captured = _run_monitor_cli(monkeypatch, [])
    kw = captured["kwargs"]
    assert kw["enable_pose"] is True
    assert kw["enable_attention"] is True
    assert kw["enable_gate"] is True
    assert kw["pi_auto"] is False
    assert kw["camera"] == "webcam"
    assert kw["hands_free"] is False
    assert kw["mic_enabled"] is False
    assert kw["mic_auto"] is False
    assert kw["auto_read_letter"] is False
    assert kw["enable_tts"] is True
    assert kw["save_samples"] is False


def test_cli_single_modes_still_work(monkeypatch):
    pose = _run_monitor_cli(monkeypatch, ["--pose"])["kwargs"]
    assert (pose["enable_pose"], pose["enable_attention"], pose["enable_gate"]) == (True, False, False)
    attn = _run_monitor_cli(monkeypatch, ["--attention"])["kwargs"]
    assert (attn["enable_pose"], attn["enable_attention"], attn["enable_gate"]) == (False, True, False)
    gate = _run_monitor_cli(monkeypatch, ["--gate"])["kwargs"]
    assert (gate["enable_pose"], gate["enable_attention"], gate["enable_gate"]) == (False, False, True)
    assert gate["camera"] == "webcam"


def test_pi_auto_hud_lines_do_not_overlap_and_footer_uses_real_hotkeys(monkeypatch):
    """Hồi quy UI: không đè chữ [POSE]/tên Cô · [MIC] góc phải · AI dưới [GATE], footer đúng 'm'/'a'."""
    from ai import main_monitor as monitor

    captured = []

    def fake_put_text(img, text, org, font, scale, color, thickness=1, *args, **kwargs):
        captured.append({"text": str(text), "org": (int(org[0]), int(org[1])), "scale": float(scale)})

    class FakePoseDetector:
        def detect(self, _img):
            return SimpleNamespace(pose_landmarks=[])

        def close(self):
            pass

    class FakeFaceDetector:
        def detect(self, _img):
            return SimpleNamespace(face_landmarks=[], face_blendshapes=None)

        def close(self):
            pass

    class FakeStability:
        def check_stability(self, _corners, _warped):
            return {"is_stable": False, "status_msg": "DAT VO O GIUA - BAM C"}

    class FakeBurst:
        def __init__(self, maxlen=5):
            self.maxlen = maxlen

        def push(self, _item):
            pass

        def clear(self):
            pass

        def pop_best(self):
            return None, 0.0

    class FakeTutor:
        configured = True
        model = "fixture"
        session_id = "sess_fixture"
        turns = 0

        def set_system_prompt(self, _prompt):
            pass

    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    camera = Mock()
    camera.isOpened.return_value = True
    camera.read.return_value = (True, frame.copy())

    publisher = Mock()
    publisher.parent_messages_url = ""
    publisher.fetch_settings.return_value = {
        "posture_bad_threshold_seconds": 10,
        "reminder_cooldown_seconds": 120,
        "debounce_seconds": 3,
        "source": "fixture",
    }
    speaker = Mock()
    speaker.is_idle.return_value = True
    speaker.quiet_seconds_remaining.return_value = 0
    speaker.say.return_value = True
    speaker.last_spoken_text = ""

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: False))
    monkeypatch.setattr(monitor, "_load_pose_detector", lambda: FakePoseDetector())
    monkeypatch.setattr(monitor, "_load_face_detector", lambda: FakeFaceDetector())
    monkeypatch.setattr(monitor, "PageStabilityDetector", lambda **_kwargs: FakeStability())
    monkeypatch.setattr(monitor, "PageBurstBuffer", lambda maxlen=5: FakeBurst(maxlen))
    monkeypatch.setattr(
        monitor, "PrivacyGateDetector",
        lambda **_kwargs: SimpleNamespace(evaluate_image=lambda *a, **k: {}, min_blur_score=50.0),
    )
    monkeypatch.setattr(monitor, "detect_page_contour", lambda _frame: (None, None))
    monkeypatch.setattr(monitor, "BackendEventPublisher", lambda: publisher)
    monkeypatch.setattr(monitor, "PageTutorClient", lambda *_args, **_kwargs: FakeTutor())
    monkeypatch.setattr(monitor, "VietnameseSpeaker", lambda enabled=True: speaker)
    monkeypatch.setattr(monitor, "CareSchedule", lambda: SimpleNamespace(update=lambda *a, **k: None))
    monkeypatch.setattr(monitor, "FamilyLetterBox", lambda: SimpleNamespace(peek=lambda: None, pending_is_remote=False, pending_message_id=None, seen_remote_ids=(), is_remote_pending=lambda _id: False, ingest_remote_message=lambda *a, **k: False, ack=lambda: True))
    monkeypatch.setattr(monitor.cv2, "putText", fake_put_text)
    monkeypatch.setattr(monitor.cv2, "VideoCapture", lambda _index: camera)
    monkeypatch.setattr(monitor.cv2, "imshow", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(monitor.cv2, "waitKey", lambda _delay: ord("q"))
    monkeypatch.setattr(monitor.cv2, "destroyAllWindows", lambda: None)

    monitor.run_monitor(
        enable_pose=True, enable_attention=True, enable_gate=True,
        camera="webcam", enable_tts=False, pi_auto=False,
    )

    texts = [item["text"] for item in captured]
    assert any(text.startswith("FPS:") for text in texts)
    assert any(text.startswith("[POSE]") for text in texts)
    assert any(text.startswith("[ATTN] Eye:") for text in texts)
    assert any(text.startswith("[PAGE]") for text in texts)
    assert any(text.startswith("[GATE]") for text in texts)
    teacher = next(
        item for item in captured
        if " | " in item["text"] and re.search(r"\[[1-6]\]$", item["text"])
    )
    mic = next(item for item in captured if item["text"].startswith("[MIC]"))
    assert teacher["org"][1] == 30
    assert mic["org"][1] == 55

    footer = next(text for text in texts if "'c': Chup" in text)
    assert "'m': Mic" in footer and "'a': Auto-Blur" in footer
    assert "'m': Auto-Blur" not in footer

    # Mọi dòng HUD cùng cột trái (trừ footer sát đáy) phải cách nhau >= 20px baseline.
    left_ys = sorted({
        item["org"][1] for item in captured
        if item["org"][0] <= 25 and item["org"][1] < 650
    })
    assert len(left_ys) >= 6
    assert all(b - a >= 20 for a, b in zip(left_ys, left_ys[1:])), left_ys
    # Dòng trạng thái AI / phiên học (vẽ khi LLM bận) phải nằm dưới [GATE], không đè lên nhau.
    source = inspect.getsource(monitor)
    gate_y = next(item["org"][1] for item in captured if item["text"].startswith("[GATE]"))
    ai_match = re.search(r"cv2\.putText\(frame, llm_text, \(20, (\d+)\)", source)
    session_match = re.search(r'f"Phien: \{tutor\.session_id\}.*?\(20, (\d+)\)', source)
    assert ai_match and session_match, "Không tìm thấy tọa độ HUD AI/Phien trong main_monitor.py"
    ai_y, session_y = int(ai_match.group(1)), int(session_match.group(1))
    assert ai_y >= gate_y + 20, (gate_y, ai_y)
    assert session_y >= ai_y + 20, (ai_y, session_y)

    # FPS góc trái và tên giáo viên góc phải cùng hàng y=30 nhưng không được chạm nhau theo chiều ngang.
    fps = next(item for item in captured if item["text"].startswith("FPS:"))
    fps_w = monitor.cv2.getTextSize(
        fps["text"], monitor.cv2.FONT_HERSHEY_SIMPLEX, fps["scale"], 2,
    )[0][0]
    assert fps["org"][0] + fps_w <= teacher["org"][0], (fps["org"], fps_w, teacher["org"])


def test_monitor_pi_auto_signature_and_wiring_keep_hotkeys():
    from ai import main_monitor as monitor

    params = inspect.signature(monitor.run_monitor).parameters
    assert params["pi_auto"].default is False
    assert params["save_samples"].default is False
    assert params["camera"].default == "webcam"
    assert params["hands_free"].default is False
    assert params["mic_enabled"].default is False
    assert params["mic_auto"].default is False
    assert params["auto_read_letter"].default is False
    assert params["enable_tts"].default is True
    assert params["enable_gate"].default is True

    source = inspect.getsource(monitor)
    assert "show_face = bool(pi_auto)" in source
    assert 'getattr(cap, "focus_on_page", None)' in source
    focus_call = source.index("_focus_detected_page()", source.index("def _focus_detected_page"))
    capture_retry = source.index("CaptureRetry(retries=capture_retries)")
    assert focus_call < capture_retry, "AF phải chạy trước khi tạo CaptureRetry"
    for key in ("c", "m", "q", "p", "n", "r", "l", "t", "g", "v", "z", "s", "x", "f", "k", "u"):
        assert f"ord('{key}')" in source, f"Mất phím tắt test '{key}'"


# ──────────────────────────────────────────────
# deploy/ Pi 5
# ──────────────────────────────────────────────


def _parse_systemd_service(path: Path) -> dict[str, list[tuple[str, str]]]:
    sections: dict[str, list[tuple[str, str]]] = {}
    current = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections.setdefault(current, [])
            continue
        assert current is not None, f"Dòng ngoài section: {line}"
        key, sep, value = line.partition("=")
        assert sep == "=", f"Dòng systemd không hợp lệ: {line}"
        sections[current].append((key.strip(), value.strip()))
    return sections


def _single(entries: list[tuple[str, str]], key: str) -> str:
    values = [value for k, value in entries if k == key]
    assert len(values) == 1, f"Thiếu hoặc trùng {key}: {values}"
    return values[0]


def test_systemd_service_runs_pi_auto_without_keyboard():
    sections = _parse_systemd_service(SERVICE_FILE)
    assert {"Unit", "Service", "Install"} <= set(sections)
    unit = sections["Unit"]
    service = sections["Service"]

    assert "graphical-session.target" in _single(unit, "After")
    assert _single(service, "Type") == "simple"
    assert _single(service, "WorkingDirectory") == "%h/ROBOTHOCTAP"
    assert _single(service, "Restart") == "always"
    assert int(_single(service, "RestartSec")) > 0
    assert _single(sections["Install"], "WantedBy") == "graphical-session.target"

    env = [value for key, value in service if key == "Environment"]
    assert "PYTHONUNBUFFERED=1" in env
    assert "ROBOT_STT_MODEL=base" in env
    assert "ROBOT_TTS_PREFER_CLOUD=0" in env
    assert "ROBOT_PICAM_WIDTH=1280" in env
    assert "ROBOT_PICAM_HEIGHT=720" in env
    env_file = [value for key, value in service if key == "EnvironmentFile"]
    assert env_file and any(".config/robothoctap/monitor.env" in value for value in env_file)

    exec_start = _single(service, "ExecStart")
    tokens = exec_start.split()
    assert tokens[0].endswith("/.venv-pi5/bin/python")
    assert "ai/main_monitor.py" in tokens
    assert "--pi-auto" in tokens
    assert "--log-metrics" in tokens
    assert "--camera" in tokens and tokens[tokens.index("--camera") + 1] == "picamera2"
    assert "--save-samples" not in tokens and "--save-samples" not in exec_start
    assert not ({"--pose", "--attention", "--gate", "--all"} & set(tokens))
    assert "--no-tts" not in tokens


def test_pi_setup_script_syntax_and_contents():
    script = SETUP_FILE.read_text(encoding="utf-8")
    result = subprocess.run(["bash", "-n", str(SETUP_FILE)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "set -euo pipefail" in script
    assert "aarch64" in script
    assert "3.11" in script
    assert "python3-picamera2" in script
    assert "--system-site-packages" in script
    assert "ai/requirements-pi5.txt" in script
    assert "vieneu" in script and "faster-whisper" in script
    assert "PiCameraCapture" in script
    assert "PiCameraCapture(width=1280, height=720)" in script
    assert "(720, 1280, 3)" in script
    lowered = script.lower()
    for forbidden in ("--save-samples", "imwrite", "capture_file", "raspistill", "libcamera-still"):
        assert forbidden not in lowered


def test_requirements_pi5_pins_runtime_without_pip_picamera2():
    lines = [line.strip() for line in REQUIREMENTS_FILE.read_text(encoding="utf-8").splitlines()]
    reqs = [line for line in lines if line and not line.startswith("#")]
    assert reqs
    names = {re.split(r"[<>=!~;\s]", req, maxsplit=1)[0].lower() for req in reqs}
    assert {"mediapipe", "opencv-contrib-python", "numpy", "requests", "sounddevice"} <= names
    assert "picamera2" not in names, "Picamera2 cài qua apt python3-picamera2 + system-site-packages"
    for req in reqs:
        assert re.match(r"^[A-Za-z0-9_.-]+\s*([<>=!~]=?.*)?$", req), f"Requirement lạ: {req}"


def test_run_full_test_help_and_mic_demo_voice_commands():
    result = subprocess.run(
        [sys.executable, str(AI_DIR / "run_full_test.py"), "--help"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "--pi-auto" in result.stdout

    spec = importlib.util.spec_from_file_location("robot_run_full_test", AI_DIR / "run_full_test.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    mic_src = inspect.getsource(module._run_mic_demo)
    assert "parse_robot_voice_command" in mic_src


def test_run_full_test_launch_pi_auto_builds_hardware_command(monkeypatch):
    spec = importlib.util.spec_from_file_location("robot_run_full_test", AI_DIR / "run_full_test.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    ok = lambda name, *_args, **_kwargs: (name, True, 0.0, "ok")  # noqa: E731
    calls = []
    monkeypatch.setattr(module, "_run_step", ok)
    monkeypatch.setattr(module, "_check_page_pipeline", lambda: ok("pipeline"))
    monkeypatch.setattr(module, "_check_privacy_gitignore", lambda: ok("gitignore"))
    monkeypatch.setattr(module, "_check_hardware", lambda: ok("hardware"))
    monkeypatch.setattr(module.subprocess, "call", lambda cmd, **kw: calls.append(cmd) or 0)
    monkeypatch.setattr(module, "_print_interactive_checklist", lambda: None)
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda name: object() if name == "picamera2" else None)
    monkeypatch.setattr(sys, "argv", ["ai/run_full_test.py", "--launch", "--pi-auto", "--skip-live"])

    assert module.main() == 0
    assert calls == [[sys.executable, "ai/main_monitor.py", "--pi-auto", "--camera", "picamera2"]]

    calls.clear()
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda _name: None)
    assert module.main() == 0
    assert calls == [[sys.executable, "ai/main_monitor.py", "--pi-auto", "--camera", "webcam"]]

    calls.clear()
    monkeypatch.setattr(
        sys, "argv",
        ["ai/run_full_test.py", "--launch", "--hands-free", "--mic-auto", "--no-tts", "--skip-live"],
    )
    assert module.main() == 0
    assert calls == [[
        sys.executable, "ai/main_monitor.py", "--all", "--hands-free", "--mic-auto", "--no-tts",
    ]]


# ──────────────────────────────────────────────
# Quy tắc bảo mật G1/G2/G5/Q10
# ──────────────────────────────────────────────


def _prod_ai_py_files() -> list[Path]:
    return sorted(
        p for p in AI_DIR.rglob("*.py")
        if not p.name.startswith("test_") and "__pycache__" not in p.parts
    )


def test_g1_q10_production_modules_do_not_write_image_or_audio_files():
    forbidden_patterns = (
        r"imwrite\s*\(",
        r"capture_file\s*\(",
        r"VideoWriter\s*\(",
        r"NamedTemporaryFile\s*\(",
        r"mkstemp\s*\(",
        r"\btempfile\b",
        r"\bwave\.open\s*\(",
        r"(?<![A-Za-z_])open\s*\([^)]*['\"][wax]b?\+?['\"]",
    )
    for path in (
        AI_DIR / "utils" / "pi_camera.py",
        AI_DIR / "audio" / "mic_listener.py",
        AI_DIR / "audio" / "stt_worker.py",
        AI_DIR / "prompts" / "voice_commands.py",
    ):
        text = path.read_text(encoding="utf-8")
        for pattern in forbidden_patterns:
            assert not re.search(pattern, text), f"{path.name} chứa mẫu ghi đĩa cấm: {pattern}"


def test_g1_q10_deploy_never_enables_sample_saving_or_image_capture_files():
    for path in (SERVICE_FILE, SETUP_FILE):
        text = path.read_text(encoding="utf-8").lower()
        for forbidden in ("--save-samples", "capture_file", "imwrite", "raspistill", "libcamera-still"):
            assert forbidden not in text, f"{path.name} chứa {forbidden}"
    service = _parse_systemd_service(SERVICE_FILE)
    exec_start = _single(service["Service"], "ExecStart")
    assert "--save-samples" not in exec_start


def test_g2_no_identity_recognition_code_in_ai_or_deploy():
    forbidden = re.compile(
        r"face_recognition|insightface|facenet|arcface|deepface|face_embedding|"
        r"recognize_face|identify_face|known_faces|face_id",
        re.IGNORECASE,
    )
    files = _prod_ai_py_files() + [SETUP_FILE, REQUIREMENTS_FILE, SERVICE_FILE]
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert not forbidden.search(text), f"{path} có dấu hiệu nhận diện danh tính (G2)"


def _imported_top_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module.split(".")[0])
    return modules


def test_g5_voice_commands_and_escalation_never_touch_network_or_files():
    forbidden_network = {"requests", "urllib", "http", "socket", "httpx", "aiohttp"}
    for path in (AI_DIR / "prompts" / "voice_commands.py", AI_DIR / "analyzers" / "escalation.py"):
        imported = _imported_top_modules(path)
        assert not (imported & forbidden_network), f"{path.name} không được tự gọi mạng: {imported}"
        text = path.read_text(encoding="utf-8")
        assert "backend_client" not in text
        assert not re.search(r"(?<![A-Za-z_])open\s*\(", text)


def test_g5_d6_text_precedes_voice_commands_and_private_chat_does_not_echo():
    from ai.analyzers.escalation import check_escalation
    from ai.prompts.voice_commands import parse_robot_voice_command

    disclosure = "Ở lớp con bị bạn đánh"
    assert check_escalation(disclosure)["needs_escalation"] is True
    assert parse_robot_voice_command(disclosure) is None

    private_cmd = parse_robot_voice_command("tâm sự với cô")
    assert private_cmd is not None
    assert private_cmd["action"] == "private_chat_on"
    assert private_cmd["question"] == ""
    assert "tâm sự với cô" not in private_cmd["ack_hint"].casefold()


def test_g5_backend_logs_contain_no_image_payload_and_escalation_omits_raw_text(monkeypatch):
    from ai.clients import backend_client

    posts = []

    class _Resp:
        status_code = 200

    def fake_post(url, json=None, timeout=None):
        posts.append({"url": url, "json": json})
        return _Resp()

    monkeypatch.setattr(backend_client.requests, "post", fake_post)
    publisher = backend_client.BackendEventPublisher(settings_url="http://laptop.invalid/settings")

    assert publisher.send_llm_log(
        "page", "Bài 2: 48 + 27 = ?", {"answer": "75", "status": "ok"}, latency_ms=120,
    ) is True
    log_payload = posts[-1]["json"]
    for forbidden_key in ("image", "image_data", "image_base64", "photo", "audio", "raw_audio"):
        assert forbidden_key not in log_payload
    serialized = str(log_payload).lower()
    assert "data:image/" not in serialized and "base64" not in serialized
    assert isinstance(log_payload["image_tokens"], int)

    assert publisher.send_escalation() is True
    escalation_payload = posts[-1]["json"]
    assert escalation_payload["event_type"] == "ESCALATION"
    assert escalation_payload["detail"] == "Cần phụ huynh/giáo viên quan tâm hỗ trợ"
