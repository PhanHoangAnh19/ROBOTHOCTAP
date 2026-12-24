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
    assert safe["report_type"] == "PERIODIC"
    assert safe["session_id"] is None


def test_parent_report_sanitizes_session_id_and_report_type():
    safe_ok = BackendEventPublisher._safe_parent_report(
        {
            "session_id": "sess_20261224_1500_ab12",
            "report_type": "SESSION_END",
            "health_flags": ["posture_repeated"],
        },
        "Tổng kết cuối buổi.",
    )
    assert safe_ok["session_id"] == "sess_20261224_1500_ab12"
    assert safe_ok["report_type"] == "SESSION_END"

    safe_bad = BackendEventPublisher._safe_parent_report(
        {
            "session_id": "invalid space / data:image",
            "report_type": "UNKNOWN",
            "needs_parent_attention": True,
        },
        "Cảnh báo.",
    )
    assert safe_bad["session_id"] is None
    assert safe_bad["report_type"] == "HEALTH_ALERT"


def test_resolve_alert_thresholds_respects_env_overrides_on_fallback(monkeypatch):
    from ai.main_monitor import _resolve_alert_thresholds

    monkeypatch.setenv("AI_POSTURE_BAD_SECONDS", "14")
    monkeypatch.setenv("AI_REMINDER_COOLDOWN_SECONDS", "95")
    monkeypatch.setenv("AI_ATTN_DEBOUNCE_SECONDS", "4.5")
    monkeypatch.setattr("ai.clients.backend_client.requests.get", Mock(return_value=_response(401, {})))

    publisher = BackendEventPublisher(base_url="http://backend.test:8000", robot_token="tok", auto_claim=False)
    cfg = _resolve_alert_thresholds(publisher)
    assert cfg["source"] == "default_fallback"
    assert cfg["posture_bad_threshold_seconds"] == 14.0
    assert cfg["reminder_cooldown_seconds"] == 95.0
    assert cfg["debounce_seconds"] == 4.5


def test_fetch_settings_uses_robot_device_token_env(monkeypatch):
    monkeypatch.delenv("BACKEND_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("ROBOT_DEVICE_TOKEN", "env-device-tok")
    get = Mock(return_value=_response(200, {"data": {"posture_bad_threshold_seconds": 12, "reminder_cooldown_seconds": 80, "debounce_seconds": 5}}))
    monkeypatch.setattr("ai.clients.backend_client.requests.get", get)

    publisher = BackendEventPublisher(base_url="http://backend.test:8000", robot_token="", auto_claim=False)
    cfg = publisher.fetch_settings()
    assert cfg["source"] == "backend_api"
    assert cfg["posture_bad_threshold_seconds"] == 12.0
    assert get.call_args.kwargs["headers"] == {"Authorization": "Bearer env-device-tok"}


def test_refresh_alert_thresholds_applies_after_auto_claim_and_web_update(monkeypatch):
    from ai.analyzers.posture_tracker import PostureDebounceTracker
    from ai.main_monitor import _refresh_alert_thresholds_if_ready

    for var in ("BACKEND_ACCESS_TOKEN", "ROBOT_DEVICE_TOKEN", "ROBOT_API_TOKEN"):
        monkeypatch.delenv(var, raising=False)

    tracker = PostureDebounceTracker(bad_duration_threshold=10.0, cooldown_seconds=120.0)
    drowsy = PostureDebounceTracker(bad_duration_threshold=3.0, cooldown_seconds=120.0)
    distract = PostureDebounceTracker(bad_duration_threshold=12.0, cooldown_seconds=120.0)

    publisher = BackendEventPublisher(base_url="http://backend.test:8000", robot_token="", auto_claim=False)
    initial_cfg = {
        "posture_bad_threshold_seconds": 10.0,
        "reminder_cooldown_seconds": 120.0,
        "debounce_seconds": 3.0,
        "source": "default_fallback",
    }

    # Chưa có token (đang chờ ghép QR): không gọi BE và giữ nguyên fallback
    get = Mock(return_value=_response(200, {"data": {"posture_bad_threshold_seconds": 18, "reminder_cooldown_seconds": 75, "debounce_seconds": 4}}))
    monkeypatch.setattr("ai.clients.backend_client.requests.get", get)
    cfg_waiting = _refresh_alert_thresholds_if_ready(publisher, initial_cfg, tracker, drowsy, distract, 12.0)
    assert cfg_waiting["source"] == "default_fallback"
    assert get.call_count == 0

    # Sau khi auto-claim/ghép QR thành công: tự lấy settings từ BE và cập nhật live các tracker
    publisher.robot_token = "claimed-device-tok"
    cfg_synced = _refresh_alert_thresholds_if_ready(publisher, cfg_waiting, tracker, drowsy, distract, 12.0)
    assert cfg_synced["source"] == "backend_api"
    assert tracker.bad_threshold == 18.0
    assert tracker.cooldown == 75.0
    assert drowsy.bad_threshold == 4.0
    assert distract.bad_threshold == 12.0
    assert distract.cooldown == 75.0

    # Khi Web đổi ngưỡng giữa phiên (debounce 15 > distract 12): cập nhật tiếp
    get.return_value = _response(200, {"data": {"posture_bad_threshold_seconds": 25, "reminder_cooldown_seconds": 60, "debounce_seconds": 15}})
    cfg_updated = _refresh_alert_thresholds_if_ready(publisher, cfg_synced, tracker, drowsy, distract, 12.0)
    assert cfg_updated["posture_bad_threshold_seconds"] == 25.0
    assert tracker.bad_threshold == 25.0
    assert tracker.cooldown == 60.0
    assert drowsy.bad_threshold == 15.0
    assert distract.bad_threshold == 15.0


def test_parent_report_payload_matches_be_fc28578_contract(monkeypatch):
    monkeypatch.setenv("ROBOT_PARENT_API", "1")
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append((url, json, headers))
        return _response(200, {"id": "101"})

    monkeypatch.setattr("ai.clients.backend_client.requests.post", fake_post)
    publisher = BackendEventPublisher(base_url="http://backend.test:8000", robot_token="dev-tok", auto_claim=False)
    assert publisher.send_parent_report({"study_turns": 0, "report_type": "SESSION_END", "session_id": "sess_01"}, "") is True

    structured = [payload for url, payload, _ in calls if url.endswith("/api/v1/parent-reports")]
    assert len(structured) == 1
    body = structured[0]
    assert "robot_id" not in body
    assert isinstance(body["duration_minutes"], float)
    assert body["report_type"] == "SESSION_END"
    assert body["session_id"] == "sess_01"
    assert body["summary_text"] != ""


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
