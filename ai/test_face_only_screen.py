"""Chế độ robot (--pi-auto): màn hình chỉ hiện mặt robot, cửa sổ camera/cảnh báo ẩn."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils.pairing_screen import render_pairing_screen  # noqa: E402

_SOURCE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "main_monitor.py"),
               encoding="utf-8").read()


def test_camera_window_hidden_by_default_in_robot_mode():
    assert 'show_camera = (not pi_auto) or os.environ.get("ROBOT_SHOW_CAMERA", "").strip() == "1"' in _SOURCE
    assert 'if show_camera:\n' in _SOURCE.replace("\r\n", "\n")
    # Cửa sổ camera chỉ được mở trong nhánh show_camera.
    body = _SOURCE.replace("\r\n", "\n")
    index = body.index('cv2.imshow("Robot Hoc Tap - Monitor", frame)')
    assert "if show_camera:" in body[index - 200:index]


def test_pairing_qr_moves_to_face_screen_when_camera_hidden():
    body = _SOURCE.replace("\r\n", "\n")
    assert "pairing_on_face = setup_screen == \"pairing\" and isinstance(pairing, dict) and not show_camera" in body
    assert "pairing_img = render_pairing_screen(pairing)" in body


def test_toggle_keys_keep_at_least_one_window():
    body = _SOURCE.replace("\r\n", "\n")
    assert "elif key == ord('w'):" in body
    f_branch = body[body.index("elif key == ord('f'):"):body.index("elif key == ord('w'):")]
    assert "show_camera = True" in f_branch
    w_branch = body[body.index("elif key == ord('w'):"):]
    assert "show_face = True" in w_branch[:400]


def test_auto_capture_gate_window_follows_camera_toggle():
    body = _SOURCE.replace("\r\n", "\n")
    assert ("if show_camera:\n                _show_gate_subwindow(privacy_gate, last_captured_target, "
            "result, subwin_moved)") in body


def test_pairing_screen_fits_robot_display():
    screen = render_pairing_screen({"code": "AB12CD34", "url": "http://192.168.1.10:5173/ghep-robot?ma=AB12CD34"})
    assert screen.shape == (480, 800, 3)


def test_robot_never_asks_child_to_press_buttons_or_retake_photo():
    """Robot không có nút: lời robot nói không được bảo bé bấm phím hay tự chụp lại."""
    from clients.llm_client import ERROR_ANSWER, FOLLOWUP_INSTRUCTION, PAGE_INSTRUCTION
    from prompts.llm_socratic import SOCRATIC_SYSTEM_PROMPT
    from prompts.teacher_personas import TEACHER_ORDER, build_teacher_system_prompt
    from feedback.care_policy import GREETING_TEXTS
    texts = [ERROR_ANSWER, PAGE_INSTRUCTION, SOCRATIC_SYSTEM_PROMPT, *GREETING_TEXTS]
    texts += [build_teacher_system_prompt(t) for t in TEACHER_ORDER]
    for text in texts:
        low = text.lower()
        assert "con chụp lại" not in low and "hoặc chụp lại" not in low, text[:80]
        assert "bấm c" not in low and "con bấm" not in low, text[:80]
    assert "bé không cần bấm gì" in FOLLOWUP_INSTRUCTION
    assert "Con bấm phím" not in _SOURCE


def test_robot_stays_silent_while_thinking():
    """Bé nói xong: không nói "cô nghe rồi" hay "để cô nghĩ chút"; chỉ đổi mặt sang đang suy nghĩ."""
    assert "Cô nghe rồi nha con, cô xem liền nhé." not in _SOURCE
    assert "nghĩ chút" not in _SOURCE and "thinking_cue" not in _SOURCE
    assert '"thinking" if llm_state["busy"]' in _SOURCE


@pytest.mark.parametrize("env, pi_auto, camera, expected", [
    (None, True, "picamera2", True),    # Pi thật: toàn màn hình
    (None, True, "webcam", False),      # test trên laptop: cửa sổ nhỏ
    (None, False, "picamera2", False),
    ("1", True, "webcam", True),
    ("0", True, "picamera2", False),
])
def test_face_window_fullscreen_on_real_pi(monkeypatch, env, pi_auto, camera, expected):
    import main_monitor
    if env is None:
        monkeypatch.delenv("ROBOT_FACE_FULLSCREEN", raising=False)
    else:
        monkeypatch.setenv("ROBOT_FACE_FULLSCREEN", env)
    assert main_monitor._face_fullscreen_enabled(pi_auto, camera) is expected


def test_fullscreen_face_uses_robot_screen_size():
    body = _SOURCE.replace("\r\n", "\n")
    assert "RobotFaceRenderer(800, 480) if face_fullscreen" in body
    assert "cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN" in body
