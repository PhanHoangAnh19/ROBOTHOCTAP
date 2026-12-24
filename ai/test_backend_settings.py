from unittest.mock import Mock

from ai.clients.backend_client import BackendEventPublisher


def test_fetch_settings_uses_robot_token_and_applies_backend_values(monkeypatch):
    monkeypatch.delenv("BACKEND_ACCESS_TOKEN", raising=False)
    response = Mock(status_code=200)
    response.json.return_value = {
        "data": {
            "posture_bad_threshold_seconds": 15,
            "reminder_cooldown_seconds": 90,
            "debounce_seconds": 4,
        }
    }
    get = Mock(return_value=response)
    monkeypatch.setattr("ai.clients.backend_client.requests.get", get)

    publisher = BackendEventPublisher(
        base_url="http://backend.test:8000",
        robot_token="device-token-123",
        auto_claim=False,
    )

    result = publisher.fetch_settings()

    assert result == {
        "posture_bad_threshold_seconds": 15.0,
        "reminder_cooldown_seconds": 90.0,
        "debounce_seconds": 4.0,
        "source": "backend_api",
    }
    get.assert_called_once_with(
        "http://backend.test:8000/api/v1/settings",
        headers={"Authorization": "Bearer device-token-123"},
        timeout=0.8,
    )


def test_fetch_settings_falls_back_when_backend_rejects_token(monkeypatch):
    monkeypatch.delenv("BACKEND_ACCESS_TOKEN", raising=False)
    get = Mock(return_value=Mock(status_code=401))
    monkeypatch.setattr("ai.clients.backend_client.requests.get", get)
    publisher = BackendEventPublisher(
        base_url="http://backend.test:8000",
        robot_token="device-token-123",
        auto_claim=False,
    )

    result = publisher.fetch_settings(
        default_bad_threshold=11,
        default_cooldown=75,
        default_debounce=5,
    )

    assert result == {
        "posture_bad_threshold_seconds": 11.0,
        "reminder_cooldown_seconds": 75.0,
        "debounce_seconds": 5.0,
        "source": "default_fallback",
    }
