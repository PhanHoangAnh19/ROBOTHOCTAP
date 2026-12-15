# Tầng repository: lưu tài khoản và phiên đăng nhập quản trị bằng SQL.
def find_by_username(connection, username):
    return connection.execute(
        "SELECT account_id, login_name, hashed_password, is_active, account_role AS role "
        "FROM admin_accounts WHERE login_name = %s",
        (username,),
    ).fetchone()


def insert(connection, username, hashed_password, role="admin"):
    return connection.execute(
        "INSERT INTO admin_accounts (login_name, hashed_password, account_role) VALUES (%s, %s, %s) "
        "RETURNING account_id",
        (username, hashed_password, role),
    ).fetchone()["account_id"]


def create_session(connection, account_id, refresh_token_digest, expires_at):
    return connection.execute(
        "INSERT INTO admin_login_sessions (account_id, refresh_token_digest, expires_at) "
        "VALUES (%s, %s, %s) RETURNING session_id",
        (account_id, refresh_token_digest, expires_at),
    ).fetchone()["session_id"]


def session(connection, session_id):
    return connection.execute(
        "SELECT s.session_id, s.account_id, s.refresh_token_digest, s.expires_at, s.is_revoked, "
        "a.login_name, a.is_active, a.account_role AS role FROM admin_login_sessions s "
        "JOIN admin_accounts a ON a.account_id = s.account_id WHERE s.session_id = %s",
        (session_id,),
    ).fetchone()


def rotate(connection, session_id, old_hash, new_hash):
    return connection.execute(
        "UPDATE admin_login_sessions SET refresh_token_digest = %s WHERE session_id = %s "
        "AND refresh_token_digest = %s AND NOT is_revoked AND expires_at > CURRENT_TIMESTAMP RETURNING session_id",
        (new_hash, session_id, old_hash),
    ).fetchone()


def revoke(connection, session_id):
    connection.execute("UPDATE admin_login_sessions SET is_revoked = TRUE WHERE session_id = %s", (session_id,))


# ── Quản lý tài khoản (trang Quản trị) ───────────────────────────────────────
_ACCOUNT_COLUMNS = "account_id AS id, login_name AS username, account_role AS role, is_active"


def list_accounts(connection, limit, offset):
    return connection.execute(
        f"SELECT {_ACCOUNT_COLUMNS} FROM admin_accounts ORDER BY account_id LIMIT %s OFFSET %s", (limit, offset),
    ).fetchall()


def get_account(connection, account_id):
    return connection.execute(
        f"SELECT {_ACCOUNT_COLUMNS} FROM admin_accounts WHERE account_id = %s", (account_id,),
    ).fetchone()


def update_account(connection, account_id, role, is_active):
    connection.execute(
        "UPDATE admin_accounts SET account_role = %s, is_active = %s WHERE account_id = %s",
        (role, is_active, account_id),
    )


def count_active_admins(connection):
    return connection.execute(
        "SELECT COUNT(*) AS n FROM admin_accounts WHERE account_role = 'admin' AND is_active",
    ).fetchone()["n"]
