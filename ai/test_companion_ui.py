"""Kiểm thử giao diện Mặt Robot biểu cảm (F3) & Privacy X-Ray (0 ghi đĩa, luôn che mặt)."""

import numpy as np
import pytest

from ai.ui.companion_face import (
    VALID_MOODS,
    RobotFaceRenderer,
    mask_sensitive_regions,
    render_privacy_xray,
)


@pytest.mark.parametrize("mood", VALID_MOODS)
def test_robot_face_renders_all_moods_in_ram(mood, tmp_path):
    renderer = RobotFaceRenderer(width=360, height=260, target_fps=6.0)
    img = renderer.render(mood=mood, now=10.0, subtitle="Test mood", snooze_seconds=95.0 if mood == "snooze" else 0.0)
    assert isinstance(img, np.ndarray)
    assert img.shape == (260, 360, 3)
    assert img.dtype == np.uint8
    assert list(tmp_path.iterdir()) == []


def test_robot_face_throttles_redraw_at_target_fps():
    renderer = RobotFaceRenderer(target_fps=5.0)  # mỗi 0.2s mới vẽ lại
    f1 = renderer.render(mood="idle", now=1.0)
    f2 = renderer.render(mood="idle", now=1.05)  # trong 0.2s + cùng trạng thái → dùng cache
    assert f2 is f1
    assert renderer.render_count == 1

    # Đổi mood lập tức vẽ lại dù chưa tới 0.2s
    f3 = renderer.render(mood="blush", now=1.08)
    assert f3 is not f1
    assert renderer.render_count == 2

    # Qua 0.2s → vẽ lại frame mới (nhịp animation)
    f4 = renderer.render(mood="blush", now=1.35)
    assert f4 is not f3
    assert renderer.render_count == 3


def test_robot_face_visual_nudge_changes_border():
    renderer = RobotFaceRenderer()
    normal = renderer.render(mood="idle", now=1.0, visual_nudge=False)
    nudged = renderer.render(mood="idle", now=1.0, visual_nudge=True)
    assert not np.array_equal(normal, nudged)


def test_mask_sensitive_regions_covers_face_box_with_solid_red():
    raw = np.full((240, 320, 3), 240, dtype=np.uint8)
    gate_res = {
        "is_safe": False,
        "status_code": "FACE_DETECTED",
        "face_boxes": [(60, 40, 100, 100)],
    }
    masked = mask_sensitive_regions(raw, gate_res)
    # Vùng mặt không còn giữ màu trắng gốc (240, 240, 240) — đã phủ đỏ BGR (55, 55, 215)
    center_pixel = masked[90, 110]
    assert int(center_pixel[2]) > 180 and int(center_pixel[0]) < 100
    # Ảnh gốc không bị sửa tại chỗ
    assert int(raw[90, 110, 0]) == 240


def test_mask_sensitive_regions_fallback_masks_full_frame_when_face_without_box():
    raw = np.full((180, 240, 3), 220, dtype=np.uint8)
    masked = mask_sensitive_regions(raw, {"is_safe": False, "status_code": "FACE_DETECTED", "face_boxes": []})
    assert int(masked[10, 10, 2]) > 180 and int(masked[10, 10, 0]) < 100


def test_privacy_xray_handles_safe_blocked_and_empty_inputs(tmp_path):
    raw = np.full((240, 320, 3), 200, dtype=np.uint8)
    page = np.full((200, 160, 3), 245, dtype=np.uint8)

    safe_board = render_privacy_xray(
        raw,
        {"is_safe": True, "status_code": "SAFE_PAGE", "skin_ratio": 0.01, "blur_score": 85.0, "sanitized_image": page},
        disk_images_written=0,
        last_payload_summary='{"event_type":"LLM_OK","tokens":120}',
    )
    assert safe_board.shape == (360, 960, 3)

    blocked_board = render_privacy_xray(
        np.zeros((0, 0, 3), dtype=np.uint8),
        {"is_safe": False, "status_code": "SKIN_EXCEEDED", "skin_ratio": 0.25, "blur_score": 40.0},
        disk_images_written=0,
    )
    assert blocked_board.shape == (360, 960, 3)
    assert not np.array_equal(safe_board, blocked_board)
    assert list(tmp_path.iterdir()) == []


def test_10cm_family_moods_are_visually_distinct():
    renderer = RobotFaceRenderer(width=320, height=240, target_fps=6.0)
    frames = {
        m: renderer.render(mood=m, now=2.0)
        for m in ("letter", "water", "break", "care")
    }
    keys = list(frames.keys())
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            assert not np.array_equal(frames[keys[i]], frames[keys[j]])


def test_teacher_themes_and_bilingual_badge_are_distinct():
    renderer = RobotFaceRenderer()
    specs = [
        ("Cô Minh · Toán", "amber", False),
        ("Cô Lan · Tiếng Việt", "rose", False),
        ("Cô Sunny · Tiếng Anh", "teal", True),
        ("Thầy Khoa · Khoa học", "emerald", False),
        ("Thầy Nam · Sử-Địa", "indigo", False),
        ("Thầy Bi · Năng khiếu", "violet", False),
    ]
    frames = [
        renderer.render(mood="idle", now=1.0 + i * 0.01, teacher_name=name, theme=theme, bilingual=bi)
        for i, (name, theme, bi) in enumerate(specs)
    ]
    assert renderer.render_count == 6
    for i in range(len(frames)):
        for j in range(i + 1, len(frames)):
            assert not np.array_equal(frames[i], frames[j])
