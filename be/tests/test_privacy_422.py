import pytest


def _count_events(db):
    return db.execute("SELECT COUNT(*) AS n FROM learning_events").fetchone()["n"]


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
def test_reject_image_and_extra_fields_returns_422(client, db, forbidden_field, forbidden_value):
    """Chặn trường ảnh và trường lạ trên /sensor-event và /ask-ai, không ghi DB."""
    before_count = _count_events(db)

    res_sensor = client.post(
        "/sensor-event",
        json={"event_type": "TU_THE_CO", "detail": "Gập cổ", forbidden_field: forbidden_value},
    )
    assert res_sensor.status_code == 422

    res_ask = client.post(
        "/ask-ai",
        json={"question": "1 + 1 bằng mấy?", "mode": "GIAI_TOAN", forbidden_field: forbidden_value},
    )
    assert res_ask.status_code == 422

    assert _count_events(db) == before_count


def test_reject_multipart_upload_returns_422(client, db):
    """Chặn gửi file nhị phân dạng multipart/form-data."""
    before_count = _count_events(db)
    assert client.post("/sensor-event", files={"file": ("trang_vo.jpg", b"fake_bytes")}).status_code == 422
    assert client.post("/ask-ai", files={"file": ("trang_vo.jpg", b"fake_bytes")}).status_code == 422
    assert _count_events(db) == before_count


def test_v1_device_endpoints_reject_images_returns_422(client, db, admin):
    """Kiểm thử cổng riêng tư 422 trên endpoint /api/v1 của thiết bị."""
    admin_headers, _ = admin
    device_id = client.post("/api/v1/devices", headers=admin_headers, json={"name": "Robot Test 422"}).json()["id"]
    token = client.post(f"/api/v1/devices/{device_id}/token", headers=admin_headers).json()["token"]
    device_headers = {"Authorization": f"Bearer {token}"}

    before_count = _count_events(db)

    res_v1_sensor = client.post(
        "/api/v1/sensor-event",
        headers=device_headers,
        json={"event_type": "TU_THE_CO", "detail": "Gập cổ", "image": "abc"},
    )
    assert res_v1_sensor.status_code == 422

    assert _count_events(db) == before_count