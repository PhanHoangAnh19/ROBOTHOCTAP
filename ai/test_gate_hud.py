"""Khoá lỗi HUD Privacy Gate gán sai lý do "bàn tay che trang" (ảnh Sếp gửi).

Sếp bấm `c` khi camera không thấy trang thật (khung trống/tối/chói) thì
`evaluate_image` trả về TOO_BLURRY / TOO_DARK / TOO_BRIGHT, nhưng `draw_hud`
lại in "[BLOCKED] VI PHAM: BAN TAY CHE TRANG VO (>15%)" trong khi telemetry
ghi da tay 0.4% — mâu thuẫn, gây hiểu nhầm khi demo.

Test này chỉ ra: với các mã lỗi chất lượng ảnh, HUD KHÔNG được gán lý do bàn
tay; còn với mã da tay thật thì phải gán đúng.
"""
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, "/home/nguyenquoc/Documents/K126/HKDN/ROBOTHOCTAP")

from ai.detectors.privacy_gate import PrivacyGateDetector  # noqa: E402


def _hud_text(status_code: str, skin_ratio: float = 0.004) -> str:
    gate = PrivacyGateDetector()
    frame = np.full((480, 640, 3), 150, np.uint8)
    result = {
        "is_safe": False,
        "status_code": status_code,
        "faces_count": 0,
        "face_boxes": [],
        "skin_ratio": skin_ratio,
        "max_cluster_ratio": 0.0,
        "skin_clusters": [],
        "blur_score": 10.0,
        "sanitized_image": None,
        "reason": "Ảnh hơi mờ, con giữ vở yên một chút nhé.",
    }
    texts = []
    with patch("ai.detectors.privacy_gate.cv2.putText",
               side_effect=lambda img, text, *a, **k: texts.append(str(text))):
        gate.draw_hud(frame, result)
    return " | ".join(texts)


class GateHudReasonTests(unittest.TestCase):
    def test_too_blurry_is_not_labelled_as_hand(self):
        text = _hud_text("TOO_BLURRY")
        self.assertNotIn("BAN TAY", text,
                         f"Ảnh mờ nhưng HUD đổ lỗi bàn tay: {text}")
        self.assertTrue(any(k in text for k in ("MO", "NHOE", "KHONG RO", "RO TRANG")),
                        f"HUD không nêu lý do mờ: {text}")

    def test_too_dark_is_not_labelled_as_hand(self):
        text = _hud_text("TOO_DARK")
        self.assertNotIn("BAN TAY", text,
                         f"Ảnh tối nhưng HUD đổ lỗi bàn tay: {text}")

    def test_too_bright_is_not_labelled_as_hand(self):
        text = _hud_text("TOO_BRIGHT")
        self.assertNotIn("BAN TAY", text,
                         f"Ảnh chói nhưng HUD đổ lỗi bàn tay: {text}")

    def test_skin_exceeded_is_labelled_as_hand(self):
        text = _hud_text("SKIN_RATIO_EXCEEDED", skin_ratio=0.25)
        self.assertIn("BAN TAY", text,
                      f"Da tay thật nhưng HUD không nêu bàn tay: {text}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
