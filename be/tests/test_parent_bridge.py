# Kiểm thử HTTP của Cầu nối Ba Mẹ trên PostgreSQL thật.
from datetime import datetime
import secrets

import pytest

from app.services.auth_service import seed_admin


API = "/api/v1"
REPORT = {
    "session_id": "sess_20261219_2000_a1b2c3",
    "report_type": "HEALTH_ALERT",
    "duration_minutes": 30,
    "posture_alerts": 3,
    "drowsy_alerts": 1,
    "distracted_alerts": 2,
    "water_breaks": 1,
    "eye_breaks": 1,
    "study_turns": 6,
    "pages_read": 2,
    "subjects_studied": ["Toán", "Tiếng Anh"],
    "health_flags": ["posture_repeated"],
    "needs_parent_attention": True,
    "summary_text": "Phiên 30 phút, 6 lượt hỏi, 3 lần nhắc tư thế.",
}
IMAGE = "data:image/png;base64,iVBORw0KGgo"


def _login(client, db, role):
    username = f"bridge_{role}_{secrets.token_hex(6)}"
    password = secrets.token_urlsafe(16)
    seed_admin(db, username, password, role)
    result = client.post(f"{API}/auth/login", json={"username": username, "password": password})
    assert result.status_code == 200
    return {"Authorization": "Bearer " + result.json()["access_token"]}


def _robot(client, admin_headers):
    result = client.post(f"{API}/devices", headers=admin_headers, json={"name": "Robot Cầu nối Ba Mẹ"})
    assert result.status_code == 200
    robot = result.json()
    result = client.post(f"{API}/devices/{robot['id']}/token", headers=admin_headers)
    assert result.status_code == 200
    return robot, {"Authorization": "Bearer " + result.json()["token"]}


def _pair(client, robot, parent_headers):
    student = client.post(f"{API}/students", headers=parent_headers, json={"nickname": "Bé thử", "grade": 3})
    assert student.status_code == 200
    result = client.post(f"{API}/students/{student.json()['id']}/robot", headers=parent_headers,
                         json={"pair_code": robot["pair_code"]})
    assert result.status_code == 200
    assert result.json()["robot"]["id"] == robot["id"]


@pytest.fixture
def robot(client, admin):
    return _robot(client, admin[0])


def test_message_delivery_is_fifo_scoped_and_idempotent(client, db, admin, robot):
    device, device_headers = robot
    parent = _login(client, db, "phu_huynh")
    _pair(client, device, parent)
    messages_url = f"{API}/devices/{device['id']}/parent-messages"
    pending_url = f"{API}/parent-messages/pending"
    created = []
    for number in range(6):
        data = {"content": "a" * 240, "sender_label": "a" * 40} if number == 5 else {"content": f"Lời nhắn {number}"}
        result = client.post(messages_url, headers=parent, json=data)
        assert result.status_code == 200
        created.append(result.json())
        assert isinstance(created[-1]["id"], str)
        assert created[-1]["status"] == "PENDING"
        assert created[-1]["sender_label"] == data.get("sender_label", "Ba mẹ")
        assert created[-1]["content"] == data["content"]
        assert datetime.fromisoformat(created[-1]["created_at"]).tzinfo is not None

    other, other_headers = _robot(client, admin[0])
    other_message = client.post(f"{API}/devices/{other['id']}/parent-messages", headers=admin[0],
                                json={"content": "Gửi robot khác"}).json()
    pending = client.get(pending_url, headers=device_headers)
    assert pending.status_code == 200
    expected = [{key: item[key] for key in ("id", "sender_label", "content", "created_at")} for item in created]
    assert pending.json() == {"items": expected[:5]}
    assert [item["id"] for item in client.get(pending_url, headers=other_headers).json()["items"]] == [other_message["id"]]

    message_id = created[0]["id"]
    ack_url = f"{API}/parent-messages/{message_id}/ack"
    assert client.post(ack_url, headers=other_headers).status_code == 404
    ack = client.post(ack_url, headers=device_headers)
    assert ack.status_code == 200
    stored = db.execute("SELECT status, delivered_at FROM parent_messages WHERE message_id = %s",
                        (int(message_id),)).fetchone()
    assert stored["status"] == "DELIVERED"
    ack_body = ack.json()
    assert set(ack_body) == {"id", "status", "delivered_at"}
    assert ack_body["id"] == message_id and ack_body["status"] == "ok"
    assert datetime.fromisoformat(ack_body["delivered_at"]) == stored["delivered_at"]
    retry = client.post(ack_url, headers=device_headers)
    assert retry.status_code == 200 and retry.json() == ack.json()
    assert client.get(pending_url, headers=device_headers).json() == {"items": expected[1:]}


def test_parent_cannot_send_or_read_outside_current_assignment(client, db, robot):
    device, device_headers = robot
    parent = _login(client, db, "phu_huynh")
    other_parent = _login(client, db, "phu_huynh")
    _pair(client, device, parent)
    root = f"{API}/devices/{device['id']}"
    assert client.post(f"{API}/parent-reports", headers=device_headers, json=REPORT).status_code == 200
    denied = client.get(f"{root}/parent-reports", headers=other_parent)
    missing = client.get(f"{API}/devices/9223372036854775807/parent-reports", headers=other_parent)
    assert denied.status_code == missing.status_code == 404
    assert denied.json() == missing.json()
    assert client.post(f"{root}/parent-messages", headers=other_parent, json={"content": "Thử gửi"}).status_code == 404
    assert client.get(f"{API}/parent-messages/pending", headers=device_headers).json() == {"items": []}


@pytest.mark.parametrize("role", ["admin", "giao_vien"])
def test_staff_can_send_and_read_for_unpaired_robot(client, db, robot, role):
    device, device_headers = robot
    staff = _login(client, db, role)
    root = f"{API}/devices/{device['id']}"
    assert client.post(f"{root}/parent-messages", headers=staff, json={"content": "Nhắc giờ học"}).status_code == 200
    report = client.post(f"{API}/parent-reports", headers=device_headers, json=REPORT)
    result = client.get(f"{root}/parent-reports", headers=staff)
    assert result.status_code == 200
    assert result.json()["items"][0]["id"] == report.json()["id"]


@pytest.mark.parametrize("change", [
    {"content": ""}, {"content": "x" * 241}, {"sender_label": "x" * 41},
    {"content": IMAGE}, {"sender_label": IMAGE}, {"file": "unexpected"},
    {"content": "data:audio/wav;base64,UklGRg=="}, {"content": "Không nhận\x00ký tự NUL"},
])
def test_message_invalid_body_leaves_no_message(client, admin, robot, change):
    device, device_headers = robot
    result = client.post(f"{API}/devices/{device['id']}/parent-messages", headers=admin[0],
                         json={"content": "Nhắc giờ học", **change})
    assert result.status_code == 422
    assert client.get(f"{API}/parent-messages/pending", headers=device_headers).json() == {"items": []}


def test_ack_rejects_extra_fields_before_delivering(client, admin, robot):
    device, device_headers = robot
    result = client.post(f"{API}/devices/{device['id']}/parent-messages", headers=admin[0],
                         json={"content": "Nhắc giờ học"})
    message_id = result.json()["id"]
    assert client.post(f"{API}/parent-messages/{message_id}/ack", headers=device_headers,
                       json={"robot_id": device["id"]}).status_code == 422
    assert client.get(f"{API}/parent-messages/pending", headers=device_headers).json()["items"][0]["id"] == message_id


def test_parent_reads_own_reports_newest_first_and_accepts_current_ai_payload(client, db, admin, robot):
    device, device_headers = robot
    parent = _login(client, db, "phu_huynh")
    _pair(client, device, parent)
    first = client.post(f"{API}/parent-reports", headers=device_headers, json=REPORT)
    ai_payload = {k: v for k, v in REPORT.items() if k not in ("session_id", "report_type")}
    ai_payload["duration_minutes"] = 12.7
    second = client.post(f"{API}/parent-reports", headers=device_headers, json=ai_payload)
    assert first.status_code == second.status_code == 200
    assert set(first.json()) == {"id"} and isinstance(first.json()["id"], str)
    stored = db.execute("SELECT robot_id, duration_minutes FROM parent_reports WHERE report_id = %s",
                        (int(second.json()["id"]),)).fetchone()
    assert stored == {"robot_id": device["id"], "duration_minutes": 12}

    _, other_device = _robot(client, admin[0])
    assert client.post(f"{API}/parent-reports", headers=other_device, json=REPORT).status_code == 200
    reports_url = f"{API}/devices/{device['id']}/parent-reports"
    result = client.get(reports_url, headers=parent)
    assert result.status_code == 200
    latest, older = result.json()["items"]
    assert latest["id"] == second.json()["id"] and older["id"] == first.json()["id"]
    assert latest["session_id"] is None and latest["report_type"] == "PERIODIC" and latest["duration_minutes"] == 12
    assert set(older) == {*REPORT, "id", "created_at"}
    assert {key: older[key] for key in REPORT} == REPORT
    assert datetime.fromisoformat(older["created_at"]).tzinfo is not None
    assert client.get(reports_url, headers=parent, params={"limit": 1}).json() == {"items": [latest]}
    assert client.get(reports_url, headers=parent, params={"limit": 101}).status_code == 422


@pytest.mark.parametrize("change", [
    {"report_type": "CUSTOM"}, {"duration_minutes": -0.1}, {"posture_alerts": -1}, {"study_turns": 2.5},
    {"pages_read": 2_147_483_648}, {"robot_id": 123}, {"device_id": "123"}, {"transcript": "unexpected"},
    {"summary_text": IMAGE}, {"subjects_studied": [IMAGE]}, {"health_flags": [IMAGE]}, {"session_id": IMAGE},
    {"summary_text": "data:video/mp4;base64,AAA="}, {"summary_text": "x" * 501}, {"session_id": "x" * 65},
    {"subjects_studied": ["x" * 49]}, {"health_flags": ["flag"] * 13},
])
def test_invalid_report_does_not_write_to_db(client, db, robot, change):
    device, device_headers = robot
    result = client.post(f"{API}/parent-reports", headers=device_headers, json={**REPORT, **change})
    assert result.status_code == 422
    assert db.execute("SELECT 1 FROM parent_reports WHERE robot_id = %s", (device["id"],)).fetchone() is None


def test_all_bridge_routes_require_the_correct_token_type(client, admin, robot):
    device, device_headers = robot
    root = f"{API}/devices/{device['id']}"
    invalid = {"Authorization": "Bearer invalid-test-token"}
    routes = [
        ("POST", f"{root}/parent-messages", {"content": "Thử"}, device_headers),
        ("GET", f"{root}/parent-reports", None, device_headers),
        ("GET", f"{API}/parent-messages/pending", None, admin[0]),
        ("POST", f"{API}/parent-messages/1/ack", None, admin[0]),
        ("POST", f"{API}/parent-reports", REPORT, admin[0]),
    ]
    for method, path, body, wrong_type in routes:
        for headers in (None, invalid, wrong_type):
            assert client.request(method, path, headers=headers, json=body).status_code == 401
