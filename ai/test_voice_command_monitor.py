"""Monitor integration checks for voice commands and D6 precedence (no hardware)."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest


class _DummyDetector:
    def close(self):
        pass


class _Camera:
    def __init__(self, frame):
        self.frame = frame
        self.focus_on_page = Mock(return_value=True)
        self.reads = 0

    def isOpened(self):
        return True

    def set(self, *_args):
        return True

    def read(self):
        self.reads += 1
        return True, self.frame.copy()

    def release(self):
        pass


class _Stt:
    available = True
    last_error = ""
    model_size = "tiny"

    def __init__(self):
        self.warm_up_async = Mock()
        self.close = Mock()


class _Mic:
    def __init__(self, _stt, on_transcript, **_kwargs):
        self.on_transcript = on_transcript

    def start(self):
        self.on_transcript(self.command)

    def close(self):
        pass


class _LetterBox:
    pending_message_id = None
    pending = False

    def peek(self):
        return "Mẹ tin con nhé!"

    def ack(self):
        self.pending = False

    def is_remote_pending(self, _message_id):
        return False

    def ingest_remote_message(self, *_args, **_kwargs):
        return False


class _Tutor:
    configured = True
    model = "fixture"
    session_id = "session-0"
    turns = 0

    def __init__(self):
        self.set_system_prompt = Mock()
        self.start_new_session = Mock(return_value="session-1")


def _run_voice_command(monkeypatch, utterance, *, escalation=False, quiet_seconds=0, repeat_result=True):
    from ai import main_monitor as monitor

    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    camera = _Camera(frame)
    publisher = Mock()
    publisher.parent_messages_url = ""
    publisher.fetch_settings.return_value = {
        "posture_bad_threshold_seconds": 10,
        "reminder_cooldown_seconds": 120,
        "debounce_seconds": 3,
        "source": "fixture",
    }
    publisher.send_escalation.return_value = True
    speaker = Mock()
    speaker.is_idle.return_value = True
    speaker.quiet_seconds_remaining.return_value = quiet_seconds
    speaker.say.return_value = True
    speaker.repeat_last.return_value = repeat_result
    speaker.last_spoken_text = ""
    tutor = _Tutor()
    stt = _Stt()
    mic = _Mic
    mic.command = utterance

    class ImmediateMic:
        def __init__(self, _stt_client, callback, **_kwargs):
            self.callback = callback

        def start(self):
            self.callback(utterance)

        def close(self):
            pass

    class Gate:
        min_blur_score = 40

        def __init__(self, **_kwargs):
            pass

        def evaluate_image(self, image, **_kwargs):
            return {"is_safe": True, "status_code": "SAFE_PAGE", "sanitized_image": image}

    class ImmediateThread:
        def __init__(self, target, args=(), daemon=None):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(monitor, "_load_pose_detector", lambda: _DummyDetector())
    monkeypatch.setattr(monitor, "_load_face_detector", lambda: _DummyDetector())
    monkeypatch.setattr(monitor, "PrivacyGateDetector", Gate)
    monkeypatch.setattr(monitor, "BackendEventPublisher", lambda: publisher)
    monkeypatch.setattr(monitor, "PageTutorClient", lambda *_args, **_kwargs: tutor)
    monkeypatch.setattr(monitor, "VietnameseSpeaker", lambda **_kwargs: speaker)
    monkeypatch.setattr(monitor, "WhisperSTTClient", lambda: stt)
    monkeypatch.setattr(monitor, "find_mic_backend", lambda: ("fake-mic", "fake"))
    monkeypatch.setattr(monitor, "MicVoiceController", ImmediateMic)
    monkeypatch.setattr(monitor, "FamilyLetterBox", _LetterBox)
    monkeypatch.setattr(monitor, "CareSchedule", lambda: SimpleNamespace(update=lambda *_a, **_k: None))
    monkeypatch.setattr(monitor, "threading", SimpleNamespace(Thread=ImmediateThread))
    monkeypatch.setattr(monitor, "_ask_followup_in_background", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(monitor.cv2, "VideoCapture", lambda _index: camera)
    monkeypatch.setattr(monitor.cv2, "imshow", lambda *_args: None)
    keys = iter((-1, ord("q")))
    monkeypatch.setattr(monitor.cv2, "waitKey", lambda _delay: next(keys, ord("q")))
    monkeypatch.setattr(monitor.cv2, "destroyAllWindows", lambda: None)
    monkeypatch.setattr(
        monitor,
        "_process_page_and_gate",
        lambda *_args, **_kwargs: (
            np.array([[10, 10], [150, 10], [150, 110], [10, 110]], dtype=np.float32),
            None,
            {"is_stable": False, "status_msg": "fixture"},
        ),
    )
    monkeypatch.setattr(
        monitor,
        "check_escalation",
        lambda _text: {"needs_escalation": bool(escalation)},
    )

    monitor.run_monitor(
        False, False, enable_gate=True, mic_enabled=True, mic_auto=False,
    )
    return monitor, camera, publisher, speaker, tutor, stt


@pytest.mark.parametrize(
    ("utterance", "expected_action"),
    [
        ("chụp vở", "page_capture"),
        ("đọc thư", "read_letter"),
        ("chơi đố vui", "start_quiz"),
        ("bé làm thầy", "start_teach_back"),
        ("tâm sự với cô", "private_chat_on"),
        ("học tiếp thôi", "private_chat_off"),
        ("nghỉ một chút", "care_break"),
        ("yên lặng", "snooze"),
        ("sang bài mới", "new_session"),
        ("đọc lại", "repeat_last"),
    ],
)
def test_voice_commands_are_dispatched_and_warmup_is_nonblocking(monkeypatch, utterance, expected_action):
    from ai.prompts.voice_commands import parse_robot_voice_command

    command = parse_robot_voice_command(utterance)
    assert command and command["action"] == expected_action
    monitor, camera, publisher, speaker, tutor, stt = _run_voice_command(monkeypatch, utterance)

    stt.warm_up_async.assert_called_once()
    if expected_action == "page_capture":
        camera.focus_on_page.assert_called_once()
        assert speaker.say.call_args.kwargs["allow_cloud"] is False
    elif expected_action == "read_letter":
        assert any("Mẹ tin con nhé!" in str(call.args) for call in speaker.say.call_args_list)
        assert any(call.kwargs.get("allow_cloud") is False for call in speaker.say.call_args_list)
    elif expected_action == "start_quiz":
        assert any("đố con" in str(call.args).casefold() for call in speaker.say.call_args_list)
    elif expected_action == "start_teach_back":
        assert speaker.say.called
    elif expected_action in {"private_chat_on", "private_chat_off"}:
        assert speaker.say.called
        assert speaker.say.call_args.kwargs["allow_cloud"] is False
    elif expected_action == "care_break":
        assert any(call.kwargs.get("allow_cloud") is True for call in speaker.say.call_args_list)
    elif expected_action == "snooze":
        speaker.toggle_quiet_mode.assert_called_once()
    elif expected_action == "new_session":
        tutor.start_new_session.assert_called_once_with(reason="manual")
        speaker.clear_repeat.assert_called_once()
    elif expected_action == "repeat_last":
        speaker.repeat_last.assert_called_once()


def test_d6_escalation_precedes_voice_command_and_does_not_start_capture(monkeypatch):
    monitor, camera, publisher, _speaker, _tutor, _stt = _run_voice_command(
        monkeypatch, "chụp vở", escalation=True,
    )
    publisher.send_escalation.assert_called_once()
    camera.focus_on_page.assert_not_called()


@pytest.mark.parametrize("utterance", [
    "Cô ơi giải bài toán 45 trừ 18 giúp con",
    "Hôm nay học bài gì vậy cô?",
    "Con đang có vấn đề ở lớp",
])
def test_normal_conversation_words_do_not_trigger_page_capture(monkeypatch, utterance):
    _monitor, camera, _publisher, _speaker, _tutor, _stt = _run_voice_command(
        monkeypatch, utterance,
    )
    camera.focus_on_page.assert_not_called()


def test_repeating_snooze_command_does_not_toggle_quiet_mode_off(monkeypatch):
    _monitor, _camera, _publisher, speaker, _tutor, _stt = _run_voice_command(
        monkeypatch, "yên lặng", quiet_seconds=25,
    )
    speaker.toggle_quiet_mode.assert_not_called()
    assert any("vẫn yên lặng" in str(call.args).casefold() for call in speaker.say.call_args_list)


def test_repeat_command_without_previous_answer_uses_truthful_fallback(monkeypatch):
    _monitor, _camera, _publisher, speaker, _tutor, _stt = _run_voice_command(
        monkeypatch, "đọc lại", repeat_result=False,
    )
    speaker.repeat_last.assert_called_once()
    assert any("chưa có câu nào để đọc lại" in str(call.args).casefold()
               for call in speaker.say.call_args_list)


def test_privacy_gate_defaults_to_strict_blocking_and_keeps_test_toggle():
    import ast
    import inspect

    from ai import main_monitor as monitor

    source = inspect.getsource(monitor.run_monitor)
    tree = ast.parse(source)
    default_values = [
        node.value.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "auto_anonymize"
                for target in node.targets)
        and isinstance(node.value, ast.Constant)
    ]
    assert default_values and default_values[0] is False
    assert "key == ord('a')" in source


def test_pi_auto_uses_vietnamese_stt_and_long_echo_guard():
    import inspect

    from ai import main_monitor as monitor

    source = inspect.getsource(monitor.run_monitor)
    assert '"language": "vi"' in source
    assert '"echo_guard_seconds": 1.1' in source


def test_mic_transcript_matching_robot_audio_is_discarded(monkeypatch):
    from ai import main_monitor as monitor

    checker = Mock(return_value=True)
    monkeypatch.setattr(monitor.mic_listener_api, "is_self_echo", checker, raising=False)
    monitor, _camera, _publisher, speaker, _tutor, _stt = _run_voice_command(
        monkeypatch, "A lô a lô siêu nhân đâu rồi?",
    )
    assert checker.called
    assert speaker.say.call_count == 0


def test_speaker_exposes_current_utterance_for_ram_echo_filter(monkeypatch):
    from ai.audio.tts_speaker import VietnameseSpeaker

    speaker = VietnameseSpeaker.__new__(VietnameseSpeaker)
    speaker._prefer_cloud = False
    speaker._stop = __import__("threading").Event()
    speaker._engines = []
    speaker._edge = None
    speaker._edge_player = None
    speaker._vieneu = None
    monkeypatch.setattr(speaker, "_speak_vieneu", lambda _text: True)

    assert speaker._speak("Cô đang nghe con nói.") is True
    assert speaker.last_spoken_text == "Cô đang nghe con nói."

