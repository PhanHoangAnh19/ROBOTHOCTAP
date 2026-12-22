"""Test: bé nói xong robot im lặng, chỉ nói "để cô nghĩ chút" khi chờ quá lâu."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from audio.tts_speaker import adapt_salutation  # noqa: E402
from feedback.thinking_cue import THINKING_CUE_TEXT, ThinkingCue  # noqa: E402


class ThinkingCueTest(unittest.TestCase):
    def test_silent_before_delay(self):
        cue = ThinkingCue(4.0)
        cue.start(100.0)
        self.assertIsNone(cue.poll(100.5, waiting=True, can_speak=True))
        self.assertIsNone(cue.poll(103.9, waiting=True, can_speak=True))
        self.assertTrue(cue.pending)

    def test_speaks_once_after_delay(self):
        cue = ThinkingCue(4.0)
        cue.start(100.0)
        self.assertEqual(cue.poll(104.0, waiting=True, can_speak=True), THINKING_CUE_TEXT)
        self.assertIsNone(cue.poll(110.0, waiting=True, can_speak=True))
        self.assertFalse(cue.pending)

    def test_answer_arrives_first_cancels(self):
        cue = ThinkingCue(4.0)
        cue.start(100.0)
        self.assertIsNone(cue.poll(102.0, waiting=False, can_speak=True))
        self.assertFalse(cue.pending)
        self.assertIsNone(cue.poll(105.0, waiting=True, can_speak=True))

    def test_waits_while_speaker_busy(self):
        cue = ThinkingCue(4.0)
        cue.start(100.0)
        self.assertIsNone(cue.poll(105.0, waiting=True, can_speak=False))
        self.assertTrue(cue.pending)
        self.assertEqual(cue.poll(106.0, waiting=True, can_speak=True), THINKING_CUE_TEXT)

    def test_never_started_is_silent(self):
        self.assertIsNone(ThinkingCue(4.0).poll(999.0, waiting=True, can_speak=True))

    def test_cancel(self):
        cue = ThinkingCue(4.0)
        cue.start(100.0)
        cue.cancel()
        self.assertIsNone(cue.poll(110.0, waiting=True, can_speak=True))

    def test_restart_resets_timer(self):
        cue = ThinkingCue(4.0)
        cue.start(100.0)
        cue.start(103.0)
        self.assertIsNone(cue.poll(105.0, waiting=True, can_speak=True))
        self.assertEqual(cue.poll(107.0, waiting=True, can_speak=True), THINKING_CUE_TEXT)

    def test_male_voice_says_thay(self):
        self.assertEqual(adapt_salutation(THINKING_CUE_TEXT, "thầy"), "Để thầy nghĩ chút nha con.")
        self.assertEqual(adapt_salutation(THINKING_CUE_TEXT, "cô"), THINKING_CUE_TEXT)


class MonitorWiringTest(unittest.TestCase):
    def test_old_ack_removed_and_cue_wired(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main_monitor.py")
        with open(path, encoding="utf-8") as f:
            source = f.read()
        self.assertNotIn("Cô nghe rồi nha con, cô xem liền nhé.", source)
        self.assertIn("thinking_cue.start(monotonic())", source)
        self.assertIn("thinking_cue.poll(", source)


if __name__ == "__main__":
    unittest.main()
