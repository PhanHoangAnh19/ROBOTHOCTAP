"""Unit checks for hands-free capture gating; no camera or image I/O required."""

from types import SimpleNamespace

from ai.main_monitor import _hands_free_capture_is_due, _page_contains_detected_face


def _due(**overrides):
    state = {
        "enabled": True,
        "gate_enabled": True,
        "capture_active": False,
        "llm_busy": False,
        "care_chat_active": False,
        "teach_back_active": False,
        "brain_break_active": False,
        "pending_followup": False,
        "speaker_idle": True,
        "page_stable": True,
        "page_available": True,
        "page_is_new": True,
        "privacy_safe": True,
        "now": 30.0,
        "last_capture_at": 18.0,
    }
    state.update(overrides)
    return _hands_free_capture_is_due(**state)


def test_new_stable_page_is_captured_at_cooldown_boundary():
    assert _due() is True


def test_same_page_or_early_cooldown_does_not_capture():
    assert _due(page_is_new=False) is False
    assert _due(now=29.99) is False


def test_capture_waits_while_any_workflow_is_active():
    for flag in (
        "capture_active",
        "llm_busy",
        "care_chat_active",
        "teach_back_active",
        "brain_break_active",
        "pending_followup",
    ):
        assert _due(**{flag: True}) is False, flag


def test_capture_requires_enabled_gate_idle_speaker_and_stable_page():
    for state in (
        {"enabled": False},
        {"gate_enabled": False},
        {"speaker_idle": False},
        {"page_stable": False},
        {"page_available": False},
    ):
        assert _due(**state) is False, state


def test_capture_requires_privacy_gate_to_be_safe():
    assert _due(privacy_safe=False) is False
    assert _due(privacy_safe=True) is True


def test_detected_face_inside_candidate_page_blocks_page_classification():
    corners = [(10, 10), (90, 10), (90, 90), (10, 90)]
    inside = [SimpleNamespace(x=0.5, y=0.5)] * 20
    outside = [SimpleNamespace(x=0.95, y=0.95)] * 20
    assert _page_contains_detected_face(
        corners, SimpleNamespace(face_landmarks=[inside]), (100, 100, 3)
    ) is True
    assert _page_contains_detected_face(
        corners, SimpleNamespace(face_landmarks=[outside]), (100, 100, 3)
    ) is False
    assert _page_contains_detected_face(corners, None, (100, 100, 3)) is False
