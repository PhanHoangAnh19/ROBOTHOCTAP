# Tầng kiểm thử: phụ huynh tự đăng ký (luôn là phụ huynh); robot tự nhận token bằng mã ghép sau khi phụ huynh ghép.
import secrets

from app.config import get_settings


def test_parent_self_register_logs_in_as_parent(client, monkeypatch):
    name = "ph_" + secrets.token_hex(4)
    res = client.post("/api/v1/auth/register", json={"username": name, "password": "matkhau123"})
    assert res.status_code == 200, res.text
    me = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + res.json()["access_token"]}).json()
    assert me == {"id": me["id"], "username": name, "role": "phu_huynh"}
    # Trùng tên -> 409; không tự chọn vai trò được; mật khẩu ngắn / tên lạ -> 422
    assert client.post("/api/v1/auth/register", json={"username": name, "password": "matkhau123"}).status_code == 409
    assert client.post("/api/v1/auth/register", json={"username": "x" + name, "password": "matkhau123", "role": "admin"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={"username": "x" + name, "password": "ngan"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={"username": "tên có dấu", "password": "matkhau123"}).status_code == 422
    # Tắt đăng ký -> 403
    monkeypatch.setattr(get_settings(), "allow_parent_signup", False)
    assert client.post("/api/v1/auth/register", json={"username": "y" + name, "password": "matkhau123"}).status_code == 403


def test_robot_claims_token_once_after_parent_pairs(client, db, admin):
    admin_h, _ = admin
    robot = client.post("/api/v1/devices", headers=admin_h, json={"name": "Robot " + secrets.token_hex(3)}).json()
    code = client.get(f"/api/v1/devices/{robot['id']}", headers=admin_h).json()["pair_code"]

    assert client.post("/api/v1/devices/claim", json={"pair_code": "ZZZZ9999"}).status_code == 404
    # Chưa ghép -> chờ
    assert client.post("/api/v1/devices/claim", json={"pair_code": code}).json() == {"status": "waiting", "token": None}

    parent = client.post("/api/v1/auth/register", json={"username": "ph_" + secrets.token_hex(4), "password": "matkhau123"}).json()
    ph = {"Authorization": "Bearer " + parent["access_token"]}
    child = client.post("/api/v1/students", headers=ph, json={"nickname": "Bin", "grade": 2}).json()
    client.post(f"/api/v1/students/{child['id']}/robot", headers=ph, json={"pair_code": code})

    # Đã ghép -> nhận token (mã ghép không phân biệt hoa thường / gạch nối), token dùng được ngay
    got = client.post("/api/v1/devices/claim", json={"pair_code": code[:4].lower() + "-" + code[4:]}).json()
    assert got["status"] == "ok" and len(got["token"]) > 20
    robot_h = {"Authorization": "Bearer " + got["token"]}
    assert client.post("/api/v1/sensor-event", headers=robot_h, json={"event_type": "TU_THE_CO", "detail": "Gập cổ"}).status_code == 200
    assert client.get("/api/v1/student-events", headers=ph).json()["events"][0]["student_nickname"] == "Bin"
    # Chỉ một lần: lần sau 409; admin thu hồi -> nhận lại được
    assert client.post("/api/v1/devices/claim", json={"pair_code": code}).status_code == 409
    client.delete(f"/api/v1/devices/{robot['id']}/token", headers=admin_h)
    assert client.post("/api/v1/devices/claim", json={"pair_code": code}).json()["status"] == "ok"


def test_teacher_invite_link_creates_teacher_once(client, admin, monkeypatch):
    admin_h, _ = admin
    parent = client.post("/api/v1/auth/register", json={"username": "ph_" + secrets.token_hex(4), "password": "matkhau123"}).json()
    ph = {"Authorization": "Bearer " + parent["access_token"]}
    # Chỉ admin tạo / xem mã mời
    assert client.post("/api/v1/invites", headers=ph, json={"note": "x"}).status_code == 403
    created = client.post("/api/v1/invites", headers=admin_h, json={"note": "Cô Lan 2A", "days": 7})
    assert created.status_code == 200, created.text
    invite = created.json()
    code = invite["code"]
    assert invite["status"] == "active" and len(code) >= 12
    listed = client.get("/api/v1/invites", headers=admin_h).json()
    assert any(i["id"] == invite["id"] for i in listed) and all("code" not in i for i in listed)  # mã rõ không hiện lại

    assert client.get("/api/v1/invites/check", params={"code": code}).json()["valid"] is True
    assert client.get("/api/v1/invites/check", params={"code": "sai-ma-moi-123"}).json()["valid"] is False

    # Mã sai -> 400; trùng tên -> 409 và mã mời vẫn còn dùng được
    name = "gv_" + secrets.token_hex(4)
    assert client.post("/api/v1/auth/register", json={"username": "x" + name, "password": "matkhau123",
                                                      "invite_code": "sai-ma-moi-123"}).status_code == 400
    taken = client.post("/api/v1/auth/register", json={"username": "admin_trung_" + secrets.token_hex(2), "password": "matkhau123"}).json()
    me_taken = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + taken["access_token"]}).json()["username"]
    assert client.post("/api/v1/auth/register", json={"username": me_taken, "password": "matkhau123",
                                                      "invite_code": code}).status_code == 409
    assert client.get("/api/v1/invites/check", params={"code": code}).json()["valid"] is True

    # Dùng mã -> tài khoản giáo viên, tạo lớp được; mã hết hiệu lực
    res = client.post("/api/v1/auth/register", json={"username": name, "password": "matkhau123", "invite_code": code})
    assert res.status_code == 200, res.text
    th = {"Authorization": "Bearer " + res.json()["access_token"]}
    assert client.get("/api/v1/auth/me", headers=th).json()["role"] == "giao_vien"
    assert client.post("/api/v1/classes", headers=th, json={"name": "2A"}).status_code == 200
    assert client.post("/api/v1/auth/register", json={"username": "y" + name, "password": "matkhau123",
                                                      "invite_code": code}).status_code == 400
    used = next(i for i in client.get("/api/v1/invites", headers=admin_h).json() if i["id"] == invite["id"])
    assert used["status"] == "used" and used["used_by_username"] == name

    # Đăng ký phụ huynh bị tắt vẫn dùng được mã mời giáo viên
    monkeypatch.setattr(get_settings(), "allow_parent_signup", False)
    code2 = client.post("/api/v1/invites", headers=admin_h, json={"days": 1}).json()["code"]
    assert client.post("/api/v1/auth/register", json={"username": "z" + name, "password": "matkhau123",
                                                      "invite_code": code2}).status_code == 200
    # Admin xóa mã mời chưa dùng -> mã vô hiệu
    inv3 = client.post("/api/v1/invites", headers=admin_h, json={}).json()
    assert client.delete(f"/api/v1/invites/{inv3['id']}", headers=admin_h).status_code == 200
    assert client.get("/api/v1/invites/check", params={"code": inv3["code"]}).json()["valid"] is False


def test_heartbeat_marks_robot_in_use(client, admin):
    """Robot báo nhịp tim bằng token -> trang Quản trị biết robot nào đang chạy (token nào đang được dùng)."""
    admin_h, _ = admin
    robot = client.post("/api/v1/devices", headers=admin_h, json={"name": "Robot " + secrets.token_hex(3)}).json()
    assert robot["has_token"] is False and robot["last_seen_at"] is None
    assert client.post("/api/v1/devices/heartbeat").status_code == 401
    assert client.post("/api/v1/devices/heartbeat", headers={"Authorization": "Bearer sai"}).status_code == 401

    token = client.post(f"/api/v1/devices/{robot['id']}/token", headers=admin_h).json()["token"]
    seen = client.get(f"/api/v1/devices/{robot['id']}", headers=admin_h).json()
    assert seen["has_token"] is True and seen["last_seen_at"] is None and "token" not in seen

    assert client.post("/api/v1/devices/heartbeat", headers={"Authorization": f"Bearer {token}"}).json() == {"status": "ok"}
    assert client.get(f"/api/v1/devices/{robot['id']}", headers=admin_h).json()["last_seen_at"] is not None

    client.delete(f"/api/v1/devices/{robot['id']}/token", headers=admin_h)
    assert client.get(f"/api/v1/devices/{robot['id']}", headers=admin_h).json()["has_token"] is False


def test_robot_self_registers_and_shows_pair_code(client, admin, monkeypatch):
    """Robot lần đầu bật máy tự đăng ký -> mã ghép (hiện QR trên màn hình); chỉ robot giữ bí mật mới nhận token."""
    from app.config import get_settings
    admin_h, _ = admin
    secret = secrets.token_urlsafe(32)
    monkeypatch.setattr(get_settings(), "public_web_url", "http://192.168.1.10:5173/")

    first = client.post("/api/v1/devices/register", json={"device_secret": secret, "label": "Pi-7A"})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["name"] == "Robot Pi-7A" and len(body["pair_code"]) == 8 and body["paired"] is False
    assert body["pair_url"] == f"http://192.168.1.10:5173/ghep-robot?ma={body['pair_code']}"
    # Khởi động lại -> vẫn là robot cũ, không tạo thêm
    assert client.post("/api/v1/devices/register", json={"device_secret": secret}).json()["pair_code"] == body["pair_code"]
    robots = [d for d in client.get("/api/v1/devices?limit=100", headers=admin_h).json() if d["pair_code"] == body["pair_code"]]
    assert len(robots) == 1 and robots[0]["self_registered"] is True
    # Bí mật quá ngắn / ký tự lạ -> 422
    assert client.post("/api/v1/devices/register", json={"device_secret": "ngan"}).status_code == 422
    assert client.post("/api/v1/devices/register", json={"device_secret": "x" * 40, "label": "<b>"}).status_code == 422


def test_self_registered_robot_token_needs_its_secret(client, db, admin):
    from tests.test_auth_family import login_as
    secret, other = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    code = client.post("/api/v1/devices/register", json={"device_secret": secret}).json()["pair_code"]
    parent = login_as(client, db, "phu_huynh")
    kid = client.post("/api/v1/students", headers=parent, json={"nickname": "Su", "grade": 1}).json()
    assert client.post(f"/api/v1/students/{kid['id']}/robot", headers=parent, json={"pair_code": code}).status_code == 200
    assert client.post("/api/v1/devices/register", json={"device_secret": secret}).json()["paired"] is True

    # Người khác thấy mã trên màn hình robot nhưng không có bí mật -> không lấy được token
    assert client.post("/api/v1/devices/claim", json={"pair_code": code}).status_code == 404
    assert client.post("/api/v1/devices/claim", json={"pair_code": code, "device_secret": other}).status_code == 404
    got = client.post("/api/v1/devices/claim", json={"pair_code": code, "device_secret": secret}).json()
    assert got["status"] == "ok" and got["token"]
    assert client.post("/api/v1/devices/heartbeat", headers={"Authorization": f"Bearer {got['token']}"}).status_code == 200


def test_self_register_can_be_locked(client, monkeypatch):
    from app.config import get_settings
    from pydantic import SecretStr
    s = get_settings()
    monkeypatch.setattr(s, "robot_provision_key", SecretStr("khoa-cai-dat"))
    payload = {"device_secret": secrets.token_urlsafe(32)}
    assert client.post("/api/v1/devices/register", json=payload).status_code == 403
    assert client.post("/api/v1/devices/register", json=payload, headers={"X-Provision-Key": "sai"}).status_code == 403
    assert client.post("/api/v1/devices/register", json=payload, headers={"X-Provision-Key": "khoa-cai-dat"}).status_code == 200
    monkeypatch.setattr(s, "allow_robot_self_register", False)
    assert client.post("/api/v1/devices/register", json=payload, headers={"X-Provision-Key": "khoa-cai-dat"}).status_code == 403
