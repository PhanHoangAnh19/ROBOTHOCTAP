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
