"""Nghiệm thu HUD cảnh báo mắt/tư thế bằng dữ liệu giả — không cần webcam.

Bối cảnh: Sếp che mắt thì HUD vẫn hiện "Mo mat" và cảnh báo chỉ chớp 1 khung
nên gần như không ai thấy. Bộ test này khoá 3 hành vi:

1. Không thấy mặt (landmark rỗng) -> phải ghi "Khong thay mat", không được ghi "Mo mat".
2. Khi nổ cảnh báo buồn ngủ, banner phải được giữ trên màn hình 4 giây
   (không chớp 1 khung) và phải in ra console.
3. Banner hết hạn đúng lúc, không dính vĩnh viễn.
"""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, "/home/nguyenquoc/Documents/K126/HKDN/ROBOTHOCTAP")

from ai.analyzers.posture_tracker import PostureDebounceTracker  # noqa: E402
from ai.main_monitor import _draw_monitor_alerts, _process_attention  # noqa: E402

W, H = 640, 480
LEFT_EYE = [33, 160, 158, 133, 153, 144]
RIGHT_EYE = [362, 385, 387, 263, 373, 380]


def _landmarks(eye_open: bool):
    """478 mốc giả: mắt mở EAR ~0.30, mắt nhắm EAR ~0.10."""
    pts = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
    height = 0.009 if eye_open else 0.003
    for indices, x0 in ((LEFT_EYE, 0.30), (RIGHT_EYE, 0.60)):
        p1, p2, p3, p4, p5, p6 = indices
        pts[p1] = SimpleNamespace(x=x0, y=0.5)
        pts[p2] = SimpleNamespace(x=x0 + 0.03, y=0.5 - height)
        pts[p3] = SimpleNamespace(x=x0 + 0.06, y=0.5 - height)
        pts[p4] = SimpleNamespace(x=x0 + 0.06, y=0.5)
        pts[p5] = SimpleNamespace(x=x0 + 0.06, y=0.5 + height)
        pts[p6] = SimpleNamespace(x=x0 + 0.03, y=0.5 + height)
    return pts


def _landmarks_looking_away(eye_open=True):
    """Mắt mở nhưng đầu quay sang trái: yaw_ratio ~0.21 (< 0.28)."""
    pts = _landmarks(eye_open)
    pts[1] = SimpleNamespace(x=0.15, y=0.5)    # mũi lệch trái
    pts[234] = SimpleNamespace(x=0.30, y=0.5)  # má trái
    pts[454] = SimpleNamespace(x=0.70, y=0.5)  # má phải
    return pts


def _blink(left, right):
    return [[SimpleNamespace(category_name="eyeBlinkLeft", score=left),
             SimpleNamespace(category_name="eyeBlinkRight", score=right)]]


def _run(sequence, drowsy_tracker, distract_tracker, announce=None):
    frame = np.zeros((H, W, 3), dtype=np.uint8)
    publisher = Mock()
    speaker = Mock()
    cache = {}
    drawn_steps = []
    for step in sequence:
        now, face_landmarks = step[0], step[1]
        blendshapes = step[2] if len(step) > 2 else None
        cache["result"] = SimpleNamespace(face_landmarks=face_landmarks,
                                          face_blendshapes=blendshapes)
        texts = []

        def fake_put_text(img, text, *args, **kwargs):
            texts.append(text)

        with patch("time.time", return_value=now), \
             patch("ai.main_monitor.monotonic", return_value=now), \
             patch("ai.main_monitor.cv2.putText", side_effect=fake_put_text):
            _process_attention(
                frame, H, W, None, publisher,
                drowsy_tracker, distract_tracker,
                run_inference=False, face_cache=cache, speaker=speaker,
                announce=announce or (lambda *a: None),
            )
        drawn_steps.append(texts)
    return drawn_steps, publisher


class AttentionHudTests(unittest.TestCase):
    def _trackers(self, threshold=1.0, cooldown=120.0):
        return (PostureDebounceTracker(threshold, cooldown),
                PostureDebounceTracker(threshold, cooldown))

    def test_no_landmarks_shows_khong_thay_mat(self):
        steps, _ = _run([(1000.0, [])], *self._trackers())
        joined = " | ".join(steps[0])
        self.assertIn("Khong thay mat", joined)
        self.assertNotIn("Mo mat", joined)

    def test_drowsy_alert_is_announced_with_detail(self):
        calls = []
        sequence = [(1000.0 + i * 0.1, [_landmarks(False)]) for i in range(16)]
        _run(sequence, *self._trackers(), announce=lambda *a, **kwargs: calls.append(a))
        drowsy = [c for c in calls if "BUON NGU" in c[1]]
        self.assertEqual(len(drowsy), 1, f"Phải báo buồn ngủ đúng 1 lần, nhận {calls}")
        y, title, detail = drowsy[0]
        self.assertEqual(y, 250)
        self.assertIn("Nhắm mắt liên tục", detail)

    def test_banner_stays_until_expiry(self):
        alerts = {250: ("CANH BAO: BUON NGU!", 104.0)}

        def visible(now):
            frame = np.zeros((H, W, 3), dtype=np.uint8)
            texts = []
            with patch("ai.main_monitor.cv2.putText",
                       side_effect=lambda img, text, *a, **k: texts.append(text)):
                _draw_monitor_alerts(frame, alerts, now)
            return any("BUON NGU" in t for t in texts)

        self.assertTrue(visible(100.0), "Banner phải hiện ngay sau khi báo")
        self.assertTrue(visible(103.9), "Banner phải còn sau ~4 giây")
        self.assertFalse(visible(104.0), "Hết 4 giây phải tắt banner")

    def test_flickering_landmarks_still_trigger_drowsy(self):
        """Đúng lỗi Sếp gặp: landmark rớt 1/4 số frame mà bộ đếm vẫn phải nổ."""
        calls = []
        sequence = []
        for i in range(50):  # 5 giây
            now = 1000.0 + i * 0.1
            faces = [] if i % 4 == 3 else [_landmarks(False)]
            sequence.append((now, faces))
        _run(sequence, *self._trackers(), announce=lambda *a, **kwargs: calls.append(a))
        drowsy = [c for c in calls if "BUON NGU" in c[1]]
        self.assertEqual(len(drowsy), 1, f"Landmark chập chờn làm mất cảnh báo: {calls}")

    def test_no_face_for_ten_seconds_warns(self):
        """Che mặt / bỏ ra khỏi khung > 10 giây phải có cảnh báo riêng."""
        calls = []
        sequence = [(1000.0 + i * 0.1, []) for i in range(150)]
        _run(sequence, *self._trackers(), announce=lambda *a, **kwargs: calls.append(a))
        warnings = [c for c in calls if "KHONG THAY MAT" in c[1]]
        self.assertEqual(len(warnings), 1, f"Không báo khi mất mặt lâu: {calls}")

    def test_turned_head_five_seconds_warns_distraction_not_drowsy(self):
        """Đúng ca Sếp gặp: quay mặt 5 giây phải báo MẤT TẬP TRUNG, không báo buồn ngủ."""
        calls = []
        sequence = [(1000.0 + i * 0.1, [_landmarks_looking_away(eye_open=True)])
                    for i in range(60)]
        _run(sequence, *self._trackers(threshold=5.0), announce=lambda *a, **kwargs: calls.append(a))
        distract = [c for c in calls if "MAT TAP TRUNG" in c[1]]
        drowsy = [c for c in calls if "BUON NGU" in c[1]]
        self.assertEqual(len(distract), 1, f"Quay đầu 5s phải báo 1 lần: {calls}")
        self.assertEqual(drowsy, [], f"Quay đầu không được báo buồn ngủ: {calls}")

    def test_looking_down_low_ear_with_open_eyes_is_not_drowsy(self):
        """Đúng ảnh Sếp: EAR 0.10 khi nhìn xuống nhưng eyeBlink thấp -> không báo oan."""
        calls = []
        sequence = [(1000.0 + i * 0.1, [_landmarks(False)], _blink(0.05, 0.04))
                    for i in range(40)]
        steps, _ = _run(sequence, *self._trackers(threshold=1.0),
                        announce=lambda *a, **kwargs: calls.append(a))
        self.assertEqual([c for c in calls if "BUON NGU" in c[1]], [],
                         f"Báo oan nhìn xuống: {calls}")
        joined = " | ".join(text for step in steps for text in step)
        self.assertIn("Mo mat", joined)
        self.assertNotIn("NHAM MAT", joined)

    def test_real_blink_with_high_ear_still_triggers_drowsy(self):
        """eyeBlink xác nhận nhắm thật thì EAR cao vẫn phải báo (không mất ca thật)."""
        calls = []
        sequence = [(1000.0 + i * 0.1, [_landmarks(True)], _blink(0.95, 0.90))
                    for i in range(20)]
        _run(sequence, *self._trackers(threshold=1.0), announce=lambda *a, **kwargs: calls.append(a))
        drowsy = [c for c in calls if "BUON NGU" in c[1]]
        self.assertEqual(len(drowsy), 1, f"Bỏ sót ca nhắm mắt thật: {calls}")

    def test_banner_is_drawn_as_solid_box_on_monitor(self):
        """Banner phải nằm trên khung hình thật, không chỉ in console."""
        frame = np.zeros((H, W, 3), dtype=np.uint8)
        _draw_monitor_alerts(frame, {250: ("CANH BAO: BUON NGU!", 200.0)}, 100.0)
        self.assertTrue(np.all(frame[230, 600] == (20, 20, 20)), "Thiếu hộp nền banner")
        self.assertTrue(np.any(np.all(frame == (80, 180, 255), axis=2)), "Thiếu chữ banner")
        self.assertTrue(np.all(frame[200, 100] == 0), "Banner tràn ra ngoài vùng cho phép")


if __name__ == "__main__":
    unittest.main(verbosity=2)
