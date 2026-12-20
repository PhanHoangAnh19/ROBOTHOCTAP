"""Contract tests for the AI ↔ parent bridge; no real network calls."""

from types import SimpleNamespace
from unittest.mock import Mock

from ai.clients.backend_client import BackendEventPublisher
from ai.utils.family_letter import FamilyLetterBox


def _response(status=200, payload=None):
    return SimpleNamespace(status_code=status, json=lambda: payload)


def test_parent_message_poll_is_opt_in_and_uses_device_bearer(monkeypatch):
    monkeypatch.delenv("ROBOT_PARENT_API", raising=False)
    monkeypatch.delenv("ROBOT_DEVICE_TOKEN", raising=False)
    get = Mock(return_value=_response(200, {"items": [{"id": "m-1", "content": "Cố lên con!"}]}))
    monkeypatch.setattr("ai.clients.backend_client.requests.get", get)
    publisher = BackendEventPublisher()
    assert publisher.fetch_pending_parent_messages() == []
    get.assert_not_called()

    monkeypatch.setenv("ROBOT_PARENT_API", "1")
    monkeypatch.setenv("ROBOT_DEVICE_TOKEN", "device-token")
    publisher = BackendEventPublisher()
    messages = publisher.fetch_pending_parent_messages()
    assert messages == [{"id": "m-1", "content": "Cố lên con!"}]
    assert get.call_args.args[0] == "http://127.0.0.1:8000/api/v1/parent-messages/pending"
    assert get.call_args.kwargs["headers"]["Authorization"] == "Bearer device-token"


def test_parent_message_poll_accepts_wrapped_or_direct_list_and_swallows_missing_endpoint(monkeypatch):
    monkeypatch.setenv("ROBOT_PARENT_API", "1")
    monkeypatch.setenv("ROBOT_DEVICE_TOKEN", "robot-token")
    get = Mock(side_effect=[_response(200, {"data": {"items": [{"id": 4, "content": "Mẹ thương con"}]}}),
                            _response(404, {})])
    monkeypatch.setattr("ai.clients.backend_client.requests.get", get)
    publisher = BackendEventPublisher()
    assert publisher.fetch_pending_parent_messages()[0]["id"] == 4
    assert publisher.fetch_pending_parent_messages() == []


def test_ack_parent_message_uses_quoted_id_and_bearer(monkeypatch):
    monkeypatch.setenv("ROBOT_PARENT_API", "1")
    monkeypatch.setenv("ROBOT_API_TOKEN", "robot-token")
    post = Mock(return_value=_response(204))
    monkeypatch.setattr("ai.clients.backend_client.requests.post", post)
    publisher = BackendEventPublisher()
    assert publisher.ack_parent_message("id/with space") is True
    assert post.call_args.args[0].endswith("/parent-messages/id%2Fwith%20space/ack")
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer robot-token"


def test_parent_report_always_uses_text_only_sensor_event_and_optional_structured_route(monkeypatch):
    monkeypatch.setenv("ROBOT_PARENT_API", "1")
    monkeypatch.setenv("ROBOT_DEVICE_TOKEN", "robot-token")
    post = Mock(side_effect=[_response(200, {"status": "ok"}), _response(404, {})])
    monkeypatch.setattr("ai.clients.backend_client.requests.post", post)
    publisher = BackendEventPublisher()
    report = {
        "duration_minutes": 18,
        "posture_alerts": 3,
        "drowsy_alerts": 2,
        "study_turns": 4,
        "pages_read": 1,
        "subjects_studied": ["Toán"],
        "health_flags": ["posture_repeated"],
        "needs_parent_attention": True,
        "summary_text": "Bé cần nghỉ mắt thêm.",
        "child_transcript": "KHÔNG ĐƯỢC GỬI NGUYÊN VĂN",
        "image": "base64-secret",
    }
    assert publisher.send_parent_report(report, "Bé cần nghỉ mắt thêm.") is True
    event = post.call_args_list[0]
    assert event.args[0] == "http://127.0.0.1:8000/sensor-event"
    assert event.kwargs["json"]["event_type"] == "CANH_BAO_SUC_KHOE"
    assert event.kwargs["json"]["detail"] == "Bé cần nghỉ mắt thêm."
    assert "image" not in event.kwargs["json"]
    assert "KHÔNG ĐƯỢC GỬI NGUYÊN VĂN" not in str([call.kwargs for call in post.call_args_list])

    structured = post.call_args_list[1]
    assert structured.args[0] == "http://127.0.0.1:8000/api/v1/parent-reports"
    assert structured.kwargs["headers"]["Authorization"] == "Bearer robot-token"
    assert "child_transcript" not in structured.kwargs["json"]
    assert "image" not in structured.kwargs["json"]


def test_parent_report_without_health_warning_uses_study_event(monkeypatch):
    monkeypatch.delenv("ROBOT_PARENT_API", raising=False)
    post = Mock(return_value=_response(200))
    monkeypatch.setattr("ai.clients.backend_client.requests.post", post)
    publisher = BackendEventPublisher()
    assert publisher.send_parent_report({"study_turns": 2}, "Bé đã học 2 lượt.") is True
    assert post.call_count == 1
    assert post.call_args.kwargs["json"]["event_type"] == "BAO_CAO_HOC_TAP"


def test_parent_report_preserves_fractional_duration():
    safe = BackendEventPublisher._safe_parent_report({"duration_minutes": 12.67}, "Báo cáo.")
    assert safe["duration_minutes"] == 12.7


def test_remote_family_messages_are_cleaned_deduplicated_and_ack_tracks_id(tmp_path):
    box = FamilyLetterBox(path=tmp_path / "no-letter.txt", env={})
    assert box.ingest_remote_message("msg-1", "https://evil.test Cố lên con nhé!", "Mẹ") is True
    assert box.ingest_remote_message("msg-1", "Lặp lại thư cũ", "Mẹ") is False
    assert box.peek() == "Mẹ nhắn con: Cố lên con nhé!"
    assert box.peek_with_id() == ("Mẹ nhắn con: Cố lên con nhé!", "msg-1")
    assert box.is_remote_pending("msg-1") is True
    assert box.ack() is True
    assert box.is_remote_pending("msg-1") is False
    assert box.ingest_remote_message("msg-1", "Lặp lại thư cũ", "Mẹ") is False
    assert box.peek() is None


def test_remote_family_letter_keeps_local_env_fallback_and_retries_until_ack(tmp_path):
    env = {"AI_FAMILY_LETTER": "Thư local dự phòng."}
    box = FamilyLetterBox(path=tmp_path / "no-letter.txt", env=env)
    box.ingest_remote_message("msg-2", "Thư từ ba.", "Ba")
    assert box.peek() == "Ba nhắn con: Thư từ ba."
    assert box.peek() == "Ba nhắn con: Thư từ ba."
    assert box.ack() is True
    assert box.peek() == "Thư local dự phòng."


def test_remote_family_letter_rejects_missing_id_or_empty_content(tmp_path):
    box = FamilyLetterBox(path=tmp_path / "no-letter.txt", env={})
    assert box.ingest_remote_message("", "Cố lên!") is False
    assert box.ingest_remote_message("msg-3", "   ") is False
    assert box.peek() is None
