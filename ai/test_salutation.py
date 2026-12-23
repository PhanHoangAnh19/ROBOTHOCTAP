"""Giọng thầy phải xưng "thầy" cả ở các câu cố định, không chỉ ở câu trả lời của LLM."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from audio.tts_speaker import VietnameseSpeaker, adapt_salutation  # noqa: E402
from prompts.voice_commands import ACTION_START_TEACH_BACK, ACK_HINTS  # noqa: E402


@pytest.mark.parametrize("text, expected", [
    ("Cô nghe rồi nha con, cô xem liền nhé.", "Thầy nghe rồi nha con, thầy xem liền nhé."),
    ("Cô đang xem bài trước; con đợi cô xíu nha.", "Thầy đang xem bài trước; con đợi thầy xíu nha."),
    ("Bây giờ cô trò mình cùng nghỉ mắt nha.", "Bây giờ thầy trò mình cùng nghỉ mắt nha."),
    ("Con ngồi thẳng lưng giúp cô nhé!", "Con ngồi thẳng lưng giúp thầy nhé!"),
])
def test_thay_voice_rewrites_self_reference(text, expected):
    assert adapt_salutation(text, "thầy") == expected


def test_co_voice_keeps_text_unchanged():
    text = "Cô nghe rồi nha con, cô xem liền nhé."
    assert adapt_salutation(text, "cô") is text


@pytest.mark.parametrize("text", [
    "Để Thầy Bi giúp con nha, xong mình quay lại học tiếp với Cô Lan nhé!",
    "Con hỏi cô Minh bài Toán nha.",
    "Cô Sunny sẽ dạy tiếng Anh cho con.",
])
def test_other_teacher_names_are_kept(text):
    assert adapt_salutation(text, "thầy") == text


@pytest.mark.parametrize("text", ["Con làm công việc nhà", "Cố lên con!", "cộng hai số", "cô"[:-1] + "ơ"])
def test_words_containing_co_are_not_touched(text):
    assert adapt_salutation(text, "thầy") == text


def test_teach_back_line_stays_sensible():
    line = ACK_HINTS[ACTION_START_TEACH_BACK]
    adapted = adapt_salutation(line, "thầy")
    assert "thầy làm học trò" in adapted
    assert "thầy, thầy làm trò" not in adapted


def test_decomposed_unicode_is_handled():
    import unicodedata
    text = unicodedata.normalize("NFD", "Cô nghe rồi nha con.")
    assert adapt_salutation(text, "thầy") == "Thầy nghe rồi nha con."


def test_say_applies_current_salutation():
    speaker = VietnameseSpeaker(enabled=False)
    speaker._ready = True
    speaker.set_voice_profile("Puck", salutation="thầy")
    assert speaker.say("Cô nghe rồi nha con, cô xem liền nhé.", remember=False)
    queued = speaker._queue.get_nowait()[0]
    assert queued == "Thầy nghe rồi nha con, thầy xem liền nhé."

    speaker.set_voice_profile("Sulafat", salutation="cô")
    assert speaker.say("Cô nghe rồi nha con.", remember=False)
    assert speaker._queue.get_nowait()[0] == "Cô nghe rồi nha con."
