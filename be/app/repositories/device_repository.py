# Tầng repository: CRUD robot và lưu bản băm token, không lưu token rõ.
import secrets

# Mã ghép robot 8 ký tự, bỏ các ký tự dễ nhầm (0/O, 1/I/L) để phụ huynh gõ tay không sai.
_PAIR_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_COLUMNS = ("robot_id AS id, robot_name AS name, robot_description AS description, is_active, created_at, "
            "pair_code, (SELECT nickname FROM students s WHERE s.robot_id = robots.robot_id) AS student_nickname, "
            "access_token_digest IS NOT NULL AS has_token, last_seen_at, register_digest IS NOT NULL AS self_registered")


def new_pair_code():
    return "".join(secrets.choice(_PAIR_ALPHABET) for _ in range(8))


def list_all(connection, limit, offset):
    return connection.execute(
        f"SELECT {_COLUMNS} FROM robots ORDER BY robot_id LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def get(connection, device_id):
    return connection.execute(f"SELECT {_COLUMNS} FROM robots WHERE robot_id = %s", (device_id,)).fetchone()


def insert(connection, name, description, is_active):
    return connection.execute(
        "INSERT INTO robots (robot_name, robot_description, is_active, pair_code) VALUES (%s, %s, %s, %s) "
        "RETURNING robot_id",
        (name, description, is_active, new_pair_code()),
    ).fetchone()["robot_id"]


def find_by_register_digest(connection, register_digest):
    return connection.execute(
        "SELECT r.robot_id AS id, r.robot_name AS name, r.pair_code, r.is_active, "
        "EXISTS (SELECT 1 FROM students s WHERE s.robot_id = r.robot_id) AS paired "
        "FROM robots r WHERE r.register_digest = %s", (register_digest,),
    ).fetchone()


def insert_self_registered(connection, name, register_digest):
    connection.execute(
        "INSERT INTO robots (robot_name, robot_description, is_active, pair_code, register_digest) "
        "VALUES (%s, 'Robot tự đăng ký', TRUE, %s, %s) ON CONFLICT DO NOTHING",
        (name, new_pair_code(), register_digest),
    )
    return find_by_register_digest(connection, register_digest)


def update(connection, device_id, name, description, is_active):
    connection.execute(
        "UPDATE robots SET robot_name = %s, robot_description = %s, is_active = %s WHERE robot_id = %s",
        (name, description, is_active, device_id),
    )


def delete(connection, device_id):
    connection.execute("DELETE FROM robots WHERE robot_id = %s", (device_id,))


def set_token(connection, device_id, access_token_digest):
    connection.execute(
        "UPDATE robots SET access_token_digest = %s WHERE robot_id = %s", (access_token_digest, device_id),
    )


def find_by_token(connection, access_token_digest):
    return connection.execute(
        "SELECT robot_id AS id, robot_name AS name FROM robots WHERE access_token_digest = %s AND is_active",
        (access_token_digest,),
    ).fetchone()


def touch(connection, device_id):
    """Ghi lần cuối robot gọi API; bỏ qua nếu vừa ghi trong 15 giây (đỡ ghi DB liên tục khi robot gửi dồn dập)."""
    connection.execute(
        "UPDATE robots SET last_seen_at = CURRENT_TIMESTAMP WHERE robot_id = %s "
        "AND (last_seen_at IS NULL OR last_seen_at < CURRENT_TIMESTAMP - INTERVAL '15 seconds')", (device_id,))


def find_by_pair_code(connection, pair_code):
    return connection.execute(
        "SELECT robot_id AS id, robot_name AS name, is_active FROM robots WHERE pair_code = %s", (pair_code,),
    ).fetchone()


def claim_state(connection, pair_code):
    """Robot theo mã ghép: đã có bé dùng chưa, đã nhận token chưa."""
    return connection.execute(
        "SELECT r.robot_id AS id, r.is_active, r.access_token_digest IS NOT NULL AS has_token, r.register_digest, "
        "EXISTS (SELECT 1 FROM students s WHERE s.robot_id = r.robot_id) AS paired "
        "FROM robots r WHERE r.pair_code = %s",
        (pair_code,),
    ).fetchone()


def set_token_if_empty(connection, device_id, access_token_digest):
    """Chỉ đặt token khi robot chưa có token (hai yêu cầu cùng lúc thì chỉ một cái thắng)."""
    return connection.execute(
        "UPDATE robots SET access_token_digest = %s WHERE robot_id = %s AND access_token_digest IS NULL",
        (access_token_digest, device_id),
    ).rowcount == 1
