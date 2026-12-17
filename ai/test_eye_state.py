"""Test chống reset bộ đếm buồn ngủ khi landmark chập chờn (lỗi Sếp gặp)."""
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, "/home/nguyenquoc/Documents/K126/HKDN/ROBOTHOCTAP")

from ai.analyzers.eye_state import EyeStateFilter, blink_closed  # noqa: E402
from ai.analyzers.posture_tracker import PostureDebounceTracker  # noqa: E402
from unittest.mock import patch  # noqa: E402


def _blendshapes(left, right):
    """Giả lập result.face_blendshapes[0] của MediaPipe."""
    return [[
        SimpleNamespace(category_name="eyeBlinkLeft", score=left),
        SimpleNamespace(category_name="eyeBlinkRight", score=right),
        SimpleNamespace(category_name="eyeLookDownLeft", score=0.9),
    ]]


class EyeStateFilterTests(unittest.TestCase):
    def test_lost_landmark_does_not_reset_drowsy_timer(self):
        """Tay che làm rớt landmark 0.3s xen kẽ: bộ đếm 3s vẫn phải nổ."""
        flt = EyeStateFilter()
        tracker = PostureDebounceTracker(bad_duration_threshold=3.0, cooldown_seconds=120.0)
        fired_at = None
        t = 1000.0
        for i in range(60):  # 6 giây, 10 mẫu/giây
            has_face = (i % 4) != 3      # cứ 4 frame mất landmark 1 frame
            ear = 0.08 if has_face else 0.0
            decision, _ = flt.update(t, has_face, ear)
            with patch("time.time", return_value=t):
                if decision is None:
                    info = tracker.update(False, [])
                else:
                    info = tracker.update(decision, ["Nham mat"])
            if info.get("alert"):
                fired_at = t - 1000.0
                break
            t += 0.1
        self.assertIsNotNone(fired_at, "Nhắm mắt xen kẽ mất landmark mà không bao giờ báo")
        self.assertLess(fired_at, 4.5, f"Báo quá muộn: {fired_at}s")

    def test_hysteresis_stops_flicker_near_threshold(self):
        """EAR dao động 0.19/0.21 quanh ngưỡng cũ không được nhấp nháy trạng thái."""
        flt = EyeStateFilter(enter=0.18, exit=0.23, alpha=1.0)
        decisions = []
        for i in range(20):
            ear = 0.19 if i % 2 == 0 else 0.21
            d, _ = flt.update(1000.0 + i * 0.1, True, ear)
            decisions.append(d)
        # Sau khi đã vào trạng thái nhắm (0.19 < 0.18? không) -> chuỗi phải ổn định
        self.assertEqual(len(set(decisions)), 1, f"Trạng thái nhấp nháy: {decisions}")

    def test_open_eyes_never_drowsy(self):
        flt = EyeStateFilter()
        for i in range(30):
            d, _ = flt.update(1000.0 + i * 0.1, True, 0.30)
            self.assertFalse(d)

    def test_long_face_loss_warns_once_with_cooldown(self):
        flt = EyeStateFilter(grace=0.8)
        # 12 giây mất mặt
        warned = []
        for i in range(120):
            now = 1000.0 + i * 0.1
            flt.update(now, False, 0.0)
            if flt.should_warn_no_face(now, threshold=10.0, cooldown=120.0):
                warned.append(round(now - 1000.0, 1))
        self.assertEqual(len(warned), 1, f"Phải báo đúng 1 lần, nhận {warned}")
        self.assertAlmostEqual(warned[0], 10.0, delta=0.3)

    def test_brief_face_loss_does_not_warn(self):
        flt = EyeStateFilter(grace=0.8)
        for i in range(5):
            now = 1000.0 + i * 0.1
            flt.update(now, False, 0.0)
            self.assertFalse(flt.should_warn_no_face(now, threshold=10.0))


class BlinkSignalTests(unittest.TestCase):
    """Khoá lỗi Sếp gặp: nhìn xuống bàn làm EAR = 0.10 nhưng mắt vẫn mở."""

    def test_blink_helper_reads_both_eyes(self):
        self.assertTrue(blink_closed(_blendshapes(0.9, 0.8)))
        self.assertFalse(blink_closed(_blendshapes(0.9, 0.1)))
        self.assertFalse(blink_closed(_blendshapes(0.1, 0.9)))
        self.assertIsNone(blink_closed(None))
        self.assertIsNone(blink_closed([]))
        self.assertIsNone(blink_closed([[SimpleNamespace(category_name="eyeLookDownLeft", score=0.9)]]))

    def test_looking_down_low_ear_is_not_drowsy_when_blink_says_open(self):
        """EAR 0.10 suốt 10 giây nhưng eyeBlink thấp -> tuyệt đối không báo buồn ngủ."""
        flt = EyeStateFilter()
        for i in range(100):
            d, _ = flt.update(1000.0 + i * 0.1, True, 0.10, blink=False)
            self.assertFalse(d, f"Báo oan nhìn xuống ở frame {i}")

    def test_blink_true_wins_even_if_ear_is_high(self):
        flt = EyeStateFilter()
        d, _ = flt.update(1000.0, True, 0.32, blink=True)
        self.assertTrue(d, "eyeBlink cao phải được coi là nhắm dù EAR cao")

    def test_no_blendshape_falls_back_to_ear(self):
        flt = EyeStateFilter(enter=0.18, alpha=1.0)
        d, _ = flt.update(1000.0, True, 0.10, blink=None)
        self.assertTrue(d, "Thiếu blendshape phải quay về ngưỡng EAR như cũ")


if __name__ == "__main__":
    unittest.main(verbosity=2)
