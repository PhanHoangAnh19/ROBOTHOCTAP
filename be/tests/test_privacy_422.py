import pytest
from fastapi.testclient import TestClient
from backend_api import app


@pytest.mark.parametrize(
    "forbidden_field,forbidden_value",
    [
        ("image", "abc"),
        ("base64", "iVBORw0KGgoAAAANSUhEUg=="),
        ("image_b64", "iVBORw0KGgoAAAANSUhEUg=="),
        ("photo", "snapshot.png"),
        ("file", "trang_vo.jpg"),
        ("video", "camera_stream.mp4"),
        ("extra_unknown_field", 123),
    ],
)
def test_reject_image_and_extra_fields_returns_422(forbidden_field, forbidden_value):
    with TestClient(app) as client:
        before_res = client.get("/events")
        assert before_res.status_code == 200
        before_count = len(before_res.json()["events"])

        res_sensor = client.post(
            "/sensor-event",
            json={
                "event_type": "TU_THE_CO",
                "detail": "Gập cổ",
                forbidden_field: forbidden_value,
            },
        )
        assert res_sensor.status_code == 422

        res_ask = client.post(
            "/ask-ai",
            json={
                "question": "1 + 1 bằng mấy?",
                "mode": "GIAI_TOAN",
                forbidden_field: forbidden_value,
            },
        )
        assert res_ask.status_code == 422

        after_res = client.get("/events")
        assert after_res.status_code == 200
        assert len(after_res.json()["events"]) == before_count