"""Khoá 2 lỗi Sếp báo: POSE báo GOOD khi không có người, và cửa sổ chụp quá nhỏ.

1. Rời khỏi khung / không đủ mốc tư thế -> phải là NO_POSE, không được GOOD.
2. Cửa sổ "Trang Vo & Cong Rieng Tu" phải mở ở 800x600 và cho kéo giãn.
"""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

sys.path.insert(0, "/home/nguyenquoc/Documents/K126/HKDN/ROBOTHOCTAP")

from ai.analyzers.posture_tracker import PostureDebounceTracker  # noqa: E402
from ai.main_monitor import _process_pose, _show_gate_subwindow  # noqa: E402

W, H = 640, 480


def _pose(visibility=0.9):
    pts = [SimpleNamespace(x=0.5, y=0.5, z=0.0, visibility=visibility) for _ in range(33)]
    # Tư thế tốt: mũi/2 tai cao hơn vai, tai thẳng trên vai cùng bên.
    pts[0] = SimpleNamespace(x=0.5, y=0.20, z=0.0, visibility=visibility)
    pts[7] = SimpleNamespace(x=0.40, y=0.25, z=0.0, visibility=visibility)
    pts[8] = SimpleNamespace(x=0.60, y=0.25, z=0.0, visibility=visibility)
    pts[11] = SimpleNamespace(x=0.40, y=0.60, z=0.0, visibility=visibility)
    pts[12] = SimpleNamespace(x=0.60, y=0.60, z=0.0, visibility=visibility)
    return SimpleNamespace(pose_landmarks=[pts])


def _run_pose(result):
    frame = np.zeros((H, W, 3), dtype=np.uint8)
    texts = []

    def fake_put_text(img, text, *a, **k):
        texts.append(str(text))

    tracker = PostureDebounceTracker(bad_duration_threshold=3.0, cooldown_seconds=120.0)
    with patch("ai.main_monitor.cv2.putText", side_effect=fake_put_text):
        _, _, info = _process_pose(
            frame, H, W, None, tracker, Mock(), False,
            {"result": result}, Mock(), Mock(),
        )
    return info, " | ".join(texts)


class PoseNoPersonTests(unittest.TestCase):
    def test_no_pose_is_not_good(self):
        info, text = _run_pose(None)
        self.assertEqual(info["state"], "NO_POSE", f"Không có người mà state={info['state']}: {text}")
        self.assertFalse(info.get("alert"))
        self.assertIn("Khong du moc tu the", text)

    def test_low_visibility_is_no_pose(self):
        info, text = _run_pose(_pose(visibility=0.1))
        self.assertEqual(info["state"], "NO_POSE", f"Mốc mờ mà state={info['state']}: {text}")
        self.assertFalse(info.get("alert"))

    def test_visible_good_posture_is_not_no_pose(self):
        info, text = _run_pose(_pose(visibility=0.95))
        self.assertNotEqual(info["state"], "NO_POSE", f"Có người rõ mà lại NO_POSE: {text}")


class GateSubwindowTests(unittest.TestCase):
    def test_subwindow_is_large_and_resizable(self):
        calls = {}
        gate = Mock()
        gate.draw_hud.return_value = np.zeros((H, W, 3), np.uint8)

        with patch("ai.main_monitor.cv2.namedWindow",
                   side_effect=lambda name, flag: calls.__setitem__("flag", flag)), \
             patch("ai.main_monitor.cv2.resizeWindow",
                   side_effect=lambda name, w, h: calls.__setitem__("size", (w, h))), \
             patch("ai.main_monitor.cv2.imshow"), \
             patch("ai.main_monitor.cv2.moveWindow"):
            _show_gate_subwindow(gate, np.zeros((H, W, 3), np.uint8), {"status_code": "SAFE_PAGE"}, [False])

        self.assertEqual(calls.get("size"), (800, 600), f"Cửa sổ chụp quá nhỏ: {calls.get('size')}")
        expected_flag = cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO
        self.assertEqual(calls.get("flag"), expected_flag,
                         "Cửa sổ chụp phải mở WINDOW_NORMAL để kéo giãn được")


if __name__ == "__main__":
    unittest.main(verbosity=2)
