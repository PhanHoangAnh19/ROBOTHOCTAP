# Tầng kiểm thử: vai trò tài khoản admin / giáo viên / phụ huynh, API /auth/me và phân quyền 403 (#17).
import secrets

import jwt
import pytest

from app.common.exceptions import BusinessError
from app.services.auth_service import seed_admin


def login_as(client, db, role):
    username = f"{role}_" + secrets.token_hex(6)
    password = secrets.token_urlsafe(16)
    seed_admin(db, username, password, role)
    tokens = client.post("/api/v1/auth/login", json={"username": username, "password": password}).json()
    return username, tokens, {"Authorization": "Bearer " + tokens["access_token"]}


def test_existing_accounts_become_admin(db):
    role = db.execute(
        "INSERT INTO admin_accounts (login_name, hashed_password) VALUES (%s, 'x') RETURNING account_role",
        ("legacy_" + secrets.token_hex(6),),
    ).fetchone()["account_role"]
    assert role == "admin"


@pytest.mark.parametrize("role", ["admin", "giao_vien", "phu_huynh"])
def test_me_and_role_claim(client, db, role):
    username, tokens, headers = login_as(client, db, role)
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json() == {"id": me.json()["id"], "username": username, "role": role}
    assert jwt.decode(tokens["access_token"], options={"verify_signature": False})["role"] == role
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).json()
    assert jwt.decode(refreshed["access_token"], options={"verify_signature": False})["role"] == role


def test_me_requires_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401


@pytest.mark.parametrize("role,method,path,body,expected", [
    ("phu_huynh", "post", "/api/v1/devices", {"name": "Robot"}, 403),
    ("phu_huynh", "get", "/api/v1/providers", None, 403),
    ("phu_huynh", "get", "/api/v1/prompts", None, 403),
    ("phu_huynh", "put", "/api/v1/settings", {"reminder_cooldown_seconds": 120}, 403),
    ("phu_huynh", "get", "/api/v1/settings", None, 200),
    ("phu_huynh", "get", "/api/v1/stats", None, 200),
    ("phu_huynh", "get", "/api/v1/events", None, 200),
    ("phu_huynh", "get", "/api/v1/llm-logs", None, 200),
    ("giao_vien", "post", "/api/v1/devices", {"name": "Robot"}, 403),
    ("giao_vien", "get", "/api/v1/providers", None, 403),
    ("giao_vien", "get", "/api/v1/prompts", None, 200),
    ("giao_vien", "put", "/api/v1/settings", {"reminder_cooldown_seconds": 120}, 200),
    ("admin", "post", "/api/v1/devices", {"name": "Robot"}, 200),
    ("admin", "get", "/api/v1/providers", None, 200),
    ("admin", "put", "/api/v1/settings", {"reminder_cooldown_seconds": 120}, 200),
])
def test_role_permissions(client, db, role, method, path, body, expected):
    _, _, headers = login_as(client, db, role)
    kwargs = {"headers": headers} | ({"json": body} if body is not None else {})
    result = getattr(client, method)(path, **kwargs)
    assert result.status_code == expected, result.text
    if expected == 403:
        assert result.json() == {"detail": "Không có quyền truy cập", "code": "forbidden"}


def test_role_change_applies_immediately(client, db):
    username, _, headers = login_as(client, db, "giao_vien")
    body = {"reminder_cooldown_seconds": 120}
    assert client.put("/api/v1/settings", headers=headers, json=body).status_code == 200
    db.execute("UPDATE admin_accounts SET account_role = 'phu_huynh' WHERE login_name = %s", (username,))
    assert client.put("/api/v1/settings", headers=headers, json=body).status_code == 403
    assert client.get("/api/v1/auth/me", headers=headers).json()["role"] == "phu_huynh"


def test_invalid_role_is_rejected(db):
    with pytest.raises(BusinessError):
        seed_admin(db, "bad_" + secrets.token_hex(6), secrets.token_urlsafe(16), "hieu_truong")
    assert db.execute("SELECT COUNT(*) AS n FROM admin_accounts WHERE login_name LIKE 'bad_%%'").fetchone()["n"] == 0


# ── Quản lý tài khoản: admin tạo / đổi vai trò / khóa (thay cho tự đăng ký) ──────────────────
def test_admin_creates_account_and_it_can_login(client, db):
    _, _, admin = login_as(client, db, "admin")
    username, password = "me_" + secrets.token_hex(4), secrets.token_urlsafe(12)
    created = client.post("/api/v1/accounts", headers=admin,
                          json={"username": username, "password": password, "role": "phu_huynh"})
    assert created.status_code == 200, created.text
    assert set(created.json()) == {"id", "username", "role", "is_active"}  # không trả mật khẩu / mã băm
    assert created.json()["role"] == "phu_huynh" and created.json()["is_active"] is True
    assert any(a["username"] == username for a in client.get("/api/v1/accounts", headers=admin).json())
    login = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert login.status_code == 200


@pytest.mark.parametrize("body,status", [
    ({"username": "ab", "password": "12345678", "role": "giao_vien"}, 422),          # tên quá ngắn
    ({"username": "co lan", "password": "12345678", "role": "giao_vien"}, 422),      # có dấu cách
    ({"username": "co_lan_x", "password": "1234567", "role": "giao_vien"}, 422),     # mật khẩu < 8
    ({"username": "co_lan_x", "password": "12345678", "role": "hieu_truong"}, 422),  # vai trò lạ
])
def test_create_account_validation(client, db, body, status):
    _, _, admin = login_as(client, db, "admin")
    assert client.post("/api/v1/accounts", headers=admin, json=body).status_code == status


def test_duplicate_username_conflict(client, db):
    username, _, admin = login_as(client, db, "admin")
    body = {"username": username, "password": "12345678", "role": "giao_vien"}
    assert client.post("/api/v1/accounts", headers=admin, json=body).status_code == 409


@pytest.mark.parametrize("role", ["giao_vien", "phu_huynh"])
def test_only_admin_manages_accounts(client, db, role):
    _, _, headers = login_as(client, db, role)
    assert client.get("/api/v1/accounts", headers=headers).status_code == 403
    body = {"username": "x_" + secrets.token_hex(4), "password": "12345678", "role": "admin"}
    assert client.post("/api/v1/accounts", headers=headers, json=body).status_code == 403


def test_lock_account_blocks_existing_session_and_login(client, db):
    _, _, admin = login_as(client, db, "admin")
    username, tokens, teacher = login_as(client, db, "giao_vien")
    account_id = client.get("/api/v1/auth/me", headers=teacher).json()["id"]
    locked = client.put(f"/api/v1/accounts/{account_id}", headers=admin, json={"role": "giao_vien", "is_active": False})
    assert locked.status_code == 200 and locked.json()["is_active"] is False
    assert client.get("/api/v1/auth/me", headers=teacher).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    unlocked = client.put(f"/api/v1/accounts/{account_id}", headers=admin, json={"role": "phu_huynh", "is_active": True})
    assert unlocked.json() == {"id": account_id, "username": username, "role": "phu_huynh", "is_active": True}


def test_admin_cannot_lock_or_demote_self(client, db):
    _, _, admin = login_as(client, db, "admin")
    me = client.get("/api/v1/auth/me", headers=admin).json()
    for body in ({"role": "giao_vien", "is_active": True}, {"role": "admin", "is_active": False}):
        result = client.put(f"/api/v1/accounts/{me['id']}", headers=admin, json=body)
        assert result.status_code == 400 and "tự khóa" in result.json()["detail"]


def test_last_active_admin_is_protected(client, db, monkeypatch):
    _, _, admin = login_as(client, db, "admin")
    other = client.post("/api/v1/accounts", headers=admin, json={
        "username": "ad_" + secrets.token_hex(4), "password": "12345678", "role": "admin"}).json()
    monkeypatch.setattr("app.repositories.admin_user_repository.count_active_admins", lambda connection: 1)
    result = client.put(f"/api/v1/accounts/{other['id']}", headers=admin, json={"role": "phu_huynh", "is_active": True})
    assert result.status_code == 400 and "ít nhất một quản trị viên" in result.json()["detail"]


def test_update_missing_account_404(client, db):
    _, _, admin = login_as(client, db, "admin")
    assert client.put("/api/v1/accounts/999999999", headers=admin,
                      json={"role": "giao_vien", "is_active": True}).status_code == 404
