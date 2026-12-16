# Tầng repository: mã mời giáo viên (chỉ lưu bản băm của mã).
_COLUMNS = (
    "i.invite_id AS id, i.note, i.created_at, i.expires_at, i.used_at, u.login_name AS used_by_username, "
    "CASE WHEN i.used_at IS NOT NULL THEN 'used' WHEN i.expires_at <= CURRENT_TIMESTAMP THEN 'expired' "
    "ELSE 'active' END AS status "
    "FROM teacher_invites i LEFT JOIN admin_accounts u ON u.account_id = i.used_by"
)


def insert(connection, code_digest, note, days, created_by):
    return connection.execute(
        "INSERT INTO teacher_invites (code_digest, note, expires_at, created_by) "
        "VALUES (%s, %s, CURRENT_TIMESTAMP + make_interval(days => %s), %s) RETURNING invite_id",
        (code_digest, note, days, created_by),
    ).fetchone()["invite_id"]


def get(connection, invite_id):
    return connection.execute(f"SELECT {_COLUMNS} WHERE i.invite_id = %s", (invite_id,)).fetchone()


def list_all(connection):
    return connection.execute(f"SELECT {_COLUMNS} ORDER BY i.invite_id DESC LIMIT 100").fetchall()


def find_active(connection, code_digest):
    return connection.execute(
        "SELECT invite_id AS id, expires_at FROM teacher_invites "
        "WHERE code_digest = %s AND used_at IS NULL AND expires_at > CURRENT_TIMESTAMP",
        (code_digest,),
    ).fetchone()


def take(connection, code_digest):
    """Giữ mã mời cho lần đăng ký này (khóa dòng: hai người dùng cùng một mã thì chỉ một người được)."""
    return connection.execute(
        "SELECT invite_id AS id FROM teacher_invites "
        "WHERE code_digest = %s AND used_at IS NULL AND expires_at > CURRENT_TIMESTAMP FOR UPDATE",
        (code_digest,),
    ).fetchone()


def mark_used(connection, invite_id, account_id):
    connection.execute(
        "UPDATE teacher_invites SET used_by = %s, used_at = CURRENT_TIMESTAMP WHERE invite_id = %s",
        (account_id, invite_id),
    )


def delete(connection, invite_id):
    connection.execute("DELETE FROM teacher_invites WHERE invite_id = %s", (invite_id,))
