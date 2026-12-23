"""End-to-end glue tests for parent-message polling in the monitor."""

from types import SimpleNamespace
from unittest.mock import Mock
import queue

import numpy as np

from ai.utils.family_letter import FamilyLetterBox


def test_opted_in_parent_message_is_auto_read_and_acked_offline(monkeypatch, tmp_path):
    from ai import main_monitor as monitor

    box = FamilyLetterBox(path=tmp_path / "missing.txt", env={})
    publisher = Mock()
    publisher.parent_messages_url = "http://backend/api/v1/parent-messages/pending"
    publisher.fetch_settings.return_value = {
        "posture_bad_threshold_seconds": 10,
        "reminder_cooldown_seconds": 120,
        "debounce_seconds": 3,
        "source": "fixture",
    }
    publisher.fetch_pending_parent_messages.return_value = [
        {"id": "parent-1", "sender_label": "Mẹ", "content": "Mẹ tin con nhé!"},
    ]
    publisher.ack_parent_message.return_value = True

    speaker = Mock()
    speaker.is_idle.return_value = True
    speaker.quiet_seconds_remaining.return_value = 0
    speaker.say.return_value = True
    camera = Mock()
    camera.isOpened.return_value = True
    camera.read.return_value = (True, np.zeros((120, 160, 3), dtype=np.uint8))

    class ImmediateThread:
        def __init__(self, target, args=(), daemon=None):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(monitor, "FamilyLetterBox", lambda: box)
    monkeypatch.setattr(monitor, "BackendEventPublisher", lambda: publisher)
    monkeypatch.setattr(monitor, "VietnameseSpeaker", lambda enabled=True: speaker)
    monkeypatch.setattr(monitor, "CareSchedule", lambda: SimpleNamespace(update=lambda *a, **k: None))
    monkeypatch.setattr(monitor, "threading", SimpleNamespace(Thread=ImmediateThread))
    monkeypatch.setattr(monitor.cv2, "VideoCapture", lambda index: camera)
    monkeypatch.setattr(monitor.cv2, "imshow", lambda *args: None)
    monkeypatch.setattr(monitor.cv2, "waitKey", lambda delay: ord("q"))
    monkeypatch.setattr(monitor.cv2, "destroyAllWindows", lambda: None)

    monitor.run_monitor(False, False, enable_gate=False, auto_read_letter=True)

    publisher.fetch_pending_parent_messages.assert_called_once()
    publisher.ack_parent_message.assert_called_once_with("parent-1")
    assert speaker.say.call_args.kwargs["allow_cloud"] is False
    assert "Mẹ nhắn con: Mẹ tin con nhé!" in speaker.say.call_args.args[0]
    assert box.peek() is None


def test_khong_tu_doc_thu_local_demo_khi_chua_co_ba_me_gui(monkeypatch, tmp_path):
    """Thư env/file local (demo) chỉ đọc thủ công; auto-read chỉ dành cho tin Ba mẹ gửi thật."""
    from ai import main_monitor as monitor

    demo_text = "Cố lên con ơi, học xong bài Toán tối mẹ thưởng kem nha!"
    box = FamilyLetterBox(path=tmp_path / "thu.txt", env={"AI_FAMILY_LETTER": demo_text})
    # Kể cả khi hộp thư đã bị chạm (pending local đang chờ) thì cũng không được tự đọc.
    assert box.peek() == demo_text
    assert box.pending_is_remote is False

    publisher = Mock()
    publisher.parent_messages_url = ""
    publisher.fetch_settings.return_value = {
        "posture_bad_threshold_seconds": 10,
        "reminder_cooldown_seconds": 120,
        "debounce_seconds": 3,
        "source": "fixture",
    }
    speaker = Mock()
    speaker.is_idle.return_value = True
    speaker.quiet_seconds_remaining.return_value = 0
    speaker.say.return_value = True
    camera = Mock()
    camera.isOpened.return_value = True
    camera.read.return_value = (True, np.zeros((120, 160, 3), dtype=np.uint8))

    class ImmediateThread:
        def __init__(self, target, args=(), daemon=None):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(monitor, "FamilyLetterBox", lambda: box)
    monkeypatch.setattr(monitor, "BackendEventPublisher", lambda: publisher)
    monkeypatch.setattr(monitor, "VietnameseSpeaker", lambda enabled=True: speaker)
    monkeypatch.setattr(monitor, "CareSchedule", lambda: SimpleNamespace(update=lambda *a, **k: None))
    monkeypatch.setattr(monitor, "threading", SimpleNamespace(Thread=ImmediateThread))
    monkeypatch.setattr(monitor.cv2, "VideoCapture", lambda index: camera)
    monkeypatch.setattr(monitor.cv2, "imshow", lambda *args: None)
    monkeypatch.setattr(monitor.cv2, "waitKey", lambda delay: ord("q"))
    monkeypatch.setattr(monitor.cv2, "destroyAllWindows", lambda: None)

    monitor.run_monitor(False, False, enable_gate=False, auto_read_letter=True)

    assert not any(demo_text in str(call) for call in speaker.say.call_args_list)
    # Chưa đọc thì thư local vẫn còn đó cho phím 'l'/lệnh thoại thủ công.
    assert box.peek() == demo_text


def test_successful_page_answer_queues_only_safe_study_metadata(monkeypatch):
    from ai import main_monitor as monitor

    transcript = "lời tâm sự riêng không đưa vào báo cáo"
    answer = {
        "status": "ok", "committed": True, "answer": "Mình làm từng bước nhé!",
        "input_tokens": 10, "output_tokens": 5, "image_tokens": 1,
        "provider": "fixture", "model": "fixture", "session_id": "s-1",
        "session_turns": 1,
    }
    tutor = Mock()
    tutor.ask_page.return_value = answer
    tutor.session_id = "s-1"
    tutor.turns = 1
    publisher = Mock()
    speaker = Mock()
    state = {"busy": True, "status": "", "latency_ms": None}
    events = queue.Queue()
    monkeypatch.setattr(monitor, "_report_llm_turn", Mock())

    monitor._ask_llm_in_background(
        tutor, publisher, b"safe-page-bytes", 100, transcript, 0.0, state, speaker,
        report_events=events, teacher_id="co_minh", subject="Toán", 
    )

    event = events.get_nowait()
    assert event == ("study_turn", "co_minh", "Toán", True)
    assert transcript not in str(event)


def test_d6_report_tracker_never_receives_the_child_text(monkeypatch):
    from ai import main_monitor as monitor

    sensitive = "bé nói điều riêng tư cần người lớn hỗ trợ"
    report = Mock()
    publisher = Mock()
    publisher.send_escalation.return_value = True
    speaker = Mock()
    llm_state = {"busy": False, "status": ""}

    class ImmediateThread:
        def __init__(self, target, args=(), daemon=None):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(monitor, "threading", SimpleNamespace(Thread=ImmediateThread))
    monkeypatch.setattr(monitor, "check_escalation", lambda text: {"needs_escalation": True})
    monitor._start_followup(
        sensitive, object(), publisher, speaker, llm_state, parent_report=report,
    )

    report.record_escalation.assert_called_once()
    assert sensitive not in str(report.record_escalation.call_args)
    assert sensitive not in str(publisher.send_escalation.call_args)

