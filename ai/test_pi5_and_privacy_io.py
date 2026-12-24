import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from ai.clients.backend_client import BackendEventPublisher
from ai.utils.pi_camera import PiCameraCapture


def test_pi_camera_reads_array_and_closes_without_saving(monkeypatch):
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    device = Mock()
    device.capture_array.return_value = frame
    monkeypatch.setitem(sys.modules, "picamera2",
                        SimpleNamespace(Picamera2=lambda: device))
    capture = PiCameraCapture()
    assert capture.isOpened()
    ok, image = capture.read()
    assert ok and image is frame
    capture.release()
    capture.release()
    assert not capture.isOpened()
    device.create_video_configuration.assert_called_once_with(
        main={"size": (640, 480), "format": "RGB888"}
    )
    device.capture_array.assert_called_once_with("main")
    device.capture_file.assert_not_called()
    device.close.assert_called_once()


def test_backend_env_sets_all_routes_and_explicit_override(monkeypatch):
    monkeypatch.setenv("BACKEND_URL", "http://laptop.local:8000/")
    publisher = BackendEventPublisher(settings_url="http://override.local/settings")
    assert publisher.backend_url == "http://laptop.local:8000/sensor-event"
    assert publisher.settings_url == "http://override.local/settings"
    assert publisher.llm_log_url == "http://laptop.local:8000/llm-log"


@pytest.mark.parametrize("safe", [True, False])
def test_default_monitor_writes_no_images_even_on_save_key(monkeypatch, tmp_path, safe):
    from ai import main_monitor as monitor

    frame = np.full((120, 160, 3), 180, np.uint8)
    camera = Mock()
    camera.read.return_value = (True, frame)
    publisher = Mock()
    publisher.fetch_settings.return_value = {
        "posture_bad_threshold_seconds": 10,
        "reminder_cooldown_seconds": 120,
        "debounce_seconds": 3,
        "source": "fixture",
    }
    gate = Mock()
    gate.evaluate_image.return_value = {
        "is_safe": safe,
        "status_code": "SAFE_PAGE" if safe else "TOO_DARK",
        "reason": "fixture",
        "sanitized_image": frame if safe else None,
    }
    worker = Mock()
    for name, value in {
        "CURRENT_DIR": str(tmp_path),
        "_load_pose_detector": Mock(return_value=None),
        "_load_face_detector": Mock(return_value=None),
        "BackendEventPublisher": Mock(return_value=publisher),
        "PageTutorClient": Mock(return_value=Mock(configured=False)),
        "PrivacyGateDetector": Mock(return_value=gate),
        "_process_page_and_gate": Mock(return_value=(None, frame, {"is_stable": True})),
        "_show_gate_subwindow": Mock(),
        "threading": SimpleNamespace(Thread=worker),
    }.items():
        monkeypatch.setattr(monitor, name, value)
    image_writer = Mock(side_effect=AssertionError("Default monitor attempted to save an image"))
    show_window = Mock()
    for name, value in {
        "VideoCapture": Mock(return_value=camera),
        "imshow": show_window,
        "waitKey": Mock(side_effect=[ord("x"), ord("f"), ord("s"), ord("c"), ord("q")]),
        "destroyAllWindows": Mock(),
        "imwrite": image_writer,
    }.items():
        monkeypatch.setattr(monitor.cv2, name, value)

    monitor.run_monitor(False, False, enable_tts=False, capture_retries=0)

    gate.evaluate_image.assert_called()
    assert worker.call_args.kwargs["target"] == (
        monitor._ask_llm_in_background if safe else publisher.send_privacy_block
    )
    image_writer.assert_not_called()
    windows = [call.args[0] for call in show_window.call_args_list]
    assert "Mat Robot" in windows
    assert windows.count("Privacy X-Ray") == 2
    assert list(tmp_path.iterdir()) == []


def test_pi_camera_handles_disconnect_and_read_after_release(monkeypatch):
    device = Mock()
    device.capture_array.side_effect = OSError("disconnected")
    device.stop.side_effect = RuntimeError("already stopped")
    monkeypatch.setitem(sys.modules, "picamera2", SimpleNamespace(Picamera2=lambda: device))
    capture = PiCameraCapture()

    assert capture.read() == (False, None)
    capture.release()
    assert capture.read() == (False, None)
    device.capture_array.assert_called_once_with("main")
    device.close.assert_called_once()


def test_pi_camera_closes_after_start_failure(monkeypatch):
    device = Mock()
    device.start.side_effect = RuntimeError("start failed")
    monkeypatch.setitem(sys.modules, "picamera2", SimpleNamespace(Picamera2=lambda: device))
    with pytest.raises(RuntimeError, match="start failed"):
        PiCameraCapture()
    device.close.assert_called_once()


@pytest.mark.parametrize("image", [
    None, np.empty((0, 0, 3), dtype=np.uint8),
    np.zeros((120, 160), dtype=np.uint8),
    np.zeros((120, 160, 1), dtype=np.uint8),
])
def test_camera_detectors_reject_unsupported_frame_without_raising(image):
    from ai.detectors.page_deskew import detect_page_contour
    from ai.detectors.privacy_gate import PrivacyGateDetector

    assert detect_page_contour(image) == (None, None)
    gate = PrivacyGateDetector(shared_face_detector=Mock(), shared_pose_detector=Mock())
    result = gate.evaluate_image(image)
    assert result["status_code"] == "EMPTY_IMAGE"
    assert not result["is_safe"]
    assert result["sanitized_image"] is None


def test_tts_ignores_legacy_piper_paths_and_ignores_empty_lines(monkeypatch, tmp_path):
    from ai.audio import tts_speaker

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ROBOT_PIPER_BIN", "~/piper")
    monkeypatch.setenv("ROBOT_PIPER_MODEL", str(tmp_path / "voice.onnx"))
    monkeypatch.setenv("ROBOT_DISABLE_VIENEU", "1")
    lookup = Mock(side_effect=lambda name: name if name in ("espeak-ng", "aplay") else None)
    monkeypatch.setattr(tts_speaker.shutil, "which", lookup)
    monkeypatch.setattr(tts_speaker.threading, "Thread", Mock())
    speaker = tts_speaker.VietnameseSpeaker()
    for text in ("", " \t", None):
        speaker.say(text)
    speaker.say("Xin chào")
    speaker.close()
    assert not any("piper" in str(call.args[0]).lower() for call in lookup.call_args_list)
    assert [name for name, *_ in speaker._engines] == ["eSpeak"]
    assert speaker._queue.get_nowait() == ("Xin chào", False, False, 0)
    assert speaker._queue.empty()


def test_reacquiring_open_eyes_discards_previously_closed_state():
    from ai.analyzers.eye_state import EyeStateFilter

    eye = EyeStateFilter()
    assert eye.update(0, True, 0.06)[0] is True
    assert eye.update(2, False, 0.0)[0] is None
    assert eye.update(3, True, 0.27)[0] is False


@pytest.mark.parametrize("raw", ["NaN", "inf", "-inf", "rác", "2"])
def test_invalid_runtime_threshold_uses_default(raw, monkeypatch):
    from ai.utils.runtime_settings import env_threshold

    monkeypatch.setenv("AI_ATTENTION_MIN_EAR", raw)
    assert env_threshold("AI_ATTENTION_MIN_EAR", 0.20, 0, 1) == 0.20


def test_failed_face_detection_blocks_capture():
    from ai.detectors.privacy_gate import PrivacyGateDetector

    detector = Mock()
    detector.detect.side_effect = RuntimeError("detector failed")
    frame = np.full((120, 160, 3), 180, np.uint8)
    gate = PrivacyGateDetector(shared_face_detector=detector, shared_pose_detector=Mock())
    result = gate.evaluate_image(frame)
    assert result["status_code"] == "PRIVACY_CHECK_FAILED"
    assert result["sanitized_image"] is None


def test_routine_voice_reminders_share_gap_but_requested_message_can_play(monkeypatch):
    from ai.audio import tts_speaker

    now = 60.0
    monkeypatch.setattr(tts_speaker, "monotonic", lambda: now)
    speaker = tts_speaker.VietnameseSpeaker(enabled=False)
    speaker.say = Mock(return_value=True)
    speaker.say_reminder("posture")
    first = speaker.say.call_args.args[0]
    speaker.say_reminder("drowsy")
    speaker.say.assert_called_once()
    speaker.say("Câu người dùng vừa yêu cầu.")
    now += tts_speaker.REMINDER_GAP_SECONDS
    speaker.say_reminder("posture")
    assert speaker.say.call_count == 3
    assert speaker.say.call_args.args[0] != first


def test_edge_fallback_streams_audio_to_player_without_writing_files(monkeypatch):
    from ai.audio import tts_speaker

    speaker = tts_speaker.VietnameseSpeaker(enabled=False)
    speaker._edge = "edge-tts"
    speaker._edge_player = "ffplay"
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        if command[0] == "edge-tts":
            return SimpleNamespace(stdout=b"mock-mp3")
        return SimpleNamespace(returncode=0)

    play = Mock(side_effect=run)
    monkeypatch.setattr(tts_speaker.subprocess, "run", play)
    assert speaker._speak_edge("Nội dung kiểm tra.")
    command, kwargs = calls[0]
    assert command[command.index("--write-media") + 1] == "-"
    assert command[command.index("--voice") + 1] == "vi-VN-HoaiMyNeural"
    assert kwargs["stdout"] == tts_speaker.subprocess.PIPE
    assert calls[1][0][0] == "ffplay"
    assert calls[1][1]["input"] == b"mock-mp3"
    assert speaker.last_spoken_source == "Edge TTS · vi-VN-HoaiMyNeural"


def test_speech_keeps_vietnamese_and_math_but_strips_markdown_and_emoji():
    from ai.audio.tts_speaker import speech_text

    assert speech_text("**Con thử** $35 + 19$ nhé 🌟") == "Con thử 35 + 19 nhé"


def test_quiet_mode_only_suppresses_automatic_speech(monkeypatch):
    from ai.audio import tts_speaker

    now = 100.0
    monkeypatch.setattr(tts_speaker, "monotonic", lambda: now)
    speaker = tts_speaker.VietnameseSpeaker(enabled=False)
    speaker.say = Mock(return_value=True)
    speaker.toggle_quiet_mode()
    assert speaker.quiet_seconds_remaining() == 300
    speaker.say_reminder("posture")
    speaker.observe_posture(False)
    assert speaker.observe_posture(True) is None
    speaker.say.assert_not_called()
    speaker.say("Phản hồi theo yêu cầu.")
    now += 300
    assert speaker.quiet_seconds_remaining() == 0
    assert speaker.say_reminder("posture")
    assert speaker.say.call_count == 2


def test_voice_reminders_have_shared_rolling_budget(monkeypatch):
    from ai.audio import tts_speaker

    now = 10.0
    monkeypatch.setenv("AI_REMINDER_VOICE_GAP", "180")
    monkeypatch.setattr(tts_speaker, "monotonic", lambda: now)
    speaker = tts_speaker.VietnameseSpeaker(enabled=False)
    speaker.say = Mock(return_value=True)
    for kind in ("posture", "drowsy", "away"):
        assert speaker.say_reminder(kind)
        now += 180
    assert not speaker.say_reminder("no_face")
    assert speaker.say.call_count == 3
    assert speaker.say("Phản hồi theo yêu cầu.")
    now = 911.0
    assert speaker.say_reminder("no_face")


def test_failed_enqueue_does_not_consume_voice_cooldown(monkeypatch):
    from ai.audio import tts_speaker

    monkeypatch.setattr(tts_speaker, "monotonic", lambda: 100.0)
    speaker = tts_speaker.VietnameseSpeaker(enabled=False)
    speaker.say = Mock(side_effect=[False, True])
    assert not speaker.say_reminder("posture")
    assert speaker.say_reminder("drowsy")


def test_monitor_groups_routine_banners_and_hides_them_in_quiet_mode(monkeypatch, capsys):
    from ai import main_monitor as monitor

    camera = Mock()
    camera.read.return_value = (True, np.zeros((240, 320, 3), dtype=np.uint8))
    publisher = Mock()
    publisher.fetch_settings.return_value = {
        "posture_bad_threshold_seconds": 10,
        "reminder_cooldown_seconds": 120,
        "debounce_seconds": 3,
        "source": "fixture",
    }
    now = 0.0
    monkeypatch.setattr(monitor, "monotonic", lambda: now)
    monkeypatch.setattr(monitor, "BackendEventPublisher", Mock(return_value=publisher))
    monkeypatch.setattr(monitor, "_load_pose_detector", Mock())
    monkeypatch.setattr(monitor.cv2, "VideoCapture", Mock(return_value=camera))
    monkeypatch.setattr(monitor.cv2, "imshow", Mock())
    monkeypatch.setattr(monitor.cv2, "destroyAllWindows", Mock())

    def pose(_frame, _h, _w, _detector, _tracker, _publisher, _infer, _cache,
             _speaker, announce, *_thresholds):
        announce(215, "POSTURE TEST", "fixture", reminder="posture")
        announce(250, "DROWSY TEST", "fixture", reminder="drowsy")
        return 0, 0, {"state": "ALERT_TRIGGERED"}

    keys = iter((-1, -1, ord("z"), ord("q")))

    def next_key(_delay):
        nonlocal now
        key = next(keys)
        if key == ord("z"):
            now += 30.0
        else:
            now += 29.0 if now == 1.0 else 1.0
        return key

    monkeypatch.setattr(monitor, "_process_pose", pose)
    monkeypatch.setattr(monitor.cv2, "waitKey", next_key)
    monitor.run_monitor(True, False, enable_gate=False, enable_tts=False)
    out = capsys.readouterr().out
    assert out.count("[POSTURE TEST]") == 2
    assert "[DROWSY TEST]" not in out


def test_edge_network_fallback_requires_explicit_cloud_permission(monkeypatch):
    from ai.audio import tts_speaker

    speaker = tts_speaker.VietnameseSpeaker(enabled=False)
    edge = Mock(return_value=True)
    monkeypatch.setattr(speaker, "_speak_vieneu", Mock(return_value=False))
    monkeypatch.setattr(speaker, "_cloud_audio", Mock(return_value=None))
    monkeypatch.setattr(speaker, "_speak_edge", edge)
    monkeypatch.setattr(speaker, "_players", [])
    monkeypatch.setattr(speaker, "_engines", [])
    phrase = tts_speaker.REMINDERS["posture"][0]
    speaker._speak(phrase)
    edge.assert_not_called()
    speaker._speak(phrase, allow_edge=True)
    edge.assert_not_called()
    speaker._speak(phrase, allow_cloud=True)
    edge.assert_called_once_with(phrase)


def test_monitor_letter_stays_unread_until_requested_and_queued(monkeypatch, capsys):
    from ai import main_monitor as monitor

    letter = Mock(pending="Thư riêng từ ba mẹ.")
    letter.peek.return_value = letter.pending
    speaker = Mock()
    speaker.is_idle.return_value = True
    speaker.quiet_seconds_remaining.return_value = 0
    speaker.say.side_effect = [False, True]
    camera = Mock()
    camera.read.return_value = (True, np.zeros((240, 320, 3), dtype=np.uint8))
    monkeypatch.setattr(monitor, "FamilyLetterBox", Mock(return_value=letter))
    monkeypatch.setattr(monitor, "VietnameseSpeaker", Mock(return_value=speaker))
    publisher = Mock()
    publisher.fetch_settings.return_value = {
        "posture_bad_threshold_seconds": 10,
        "reminder_cooldown_seconds": 120,
        "debounce_seconds": 3,
        "source": "fixture",
    }
    monkeypatch.setattr(monitor, "BackendEventPublisher", Mock(return_value=publisher))
    schedule = Mock()
    schedule.update.return_value = None
    monkeypatch.setattr(monitor, "CareSchedule", Mock(return_value=schedule))
    monkeypatch.setattr(monitor.cv2, "VideoCapture", Mock(return_value=camera))
    monkeypatch.setattr(monitor.cv2, "imshow", Mock())
    monkeypatch.setattr(monitor.cv2, "destroyAllWindows", Mock())

    def keys():
        letter.ack.assert_not_called()
        yield -1
        speaker.say.assert_not_called()
        yield ord("l")
        letter.ack.assert_not_called()
        yield ord("l")
        letter.ack.assert_called_once()
        yield ord("q")

    monkeypatch.setattr(monitor.cv2, "waitKey", Mock(side_effect=keys()))
    monitor.run_monitor(False, False, enable_gate=False, enable_tts=True)
    assert speaker.say.call_count == 2
    assert letter.pending not in capsys.readouterr().out
