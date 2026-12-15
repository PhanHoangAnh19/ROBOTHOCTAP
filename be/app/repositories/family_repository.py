# Tầng repository: hồ sơ con (biệt danh + khối lớp), lớp học, con trong lớp và sự kiện theo phạm vi vai trò.
_STUDENT = (
    "s.student_id AS id, s.nickname, s.grade, s.parent_account_id AS parent_id, s.created_at, "
    "s.robot_id, r.robot_name, "
    "COALESCE((SELECT json_agg(json_build_object('id', c.class_id, 'name', c.class_name) ORDER BY c.class_name) "
    "          FROM class_students cs JOIN classes c ON c.class_id = cs.class_id "
    "          WHERE cs.student_id = s.student_id), '[]'::json) AS classes "
    "FROM students s LEFT JOIN robots r ON r.robot_id = s.robot_id"
)


# ── Hồ sơ con ───────────────────────────────────────────────────────────────
def insert_student(connection, parent_id, nickname, grade):
    return connection.execute(
        "INSERT INTO students (parent_account_id, nickname, grade) VALUES (%s, %s, %s) RETURNING student_id",
        (parent_id, nickname, grade),
    ).fetchone()["student_id"]


def get_student(connection, student_id):
    return connection.execute(f"SELECT {_STUDENT} WHERE s.student_id = %s", (student_id,)).fetchone()


def students_of_parent(connection, parent_id):
    return connection.execute(f"SELECT {_STUDENT} WHERE s.parent_account_id = %s ORDER BY s.student_id",
                              (parent_id,)).fetchall()


def students_of_teacher(connection, teacher_id):
    return connection.execute(
        f"SELECT {_STUDENT} WHERE s.student_id IN (SELECT cs.student_id FROM class_students cs "
        "JOIN classes c ON c.class_id = cs.class_id WHERE c.teacher_account_id = %s) ORDER BY s.nickname",
        (teacher_id,),
    ).fetchall()


def all_students(connection):
    return connection.execute(f"SELECT {_STUDENT} ORDER BY s.student_id").fetchall()


def update_student(connection, student_id, nickname, grade):
    connection.execute("UPDATE students SET nickname = %s, grade = %s WHERE student_id = %s",
                       (nickname, grade, student_id))


def delete_student(connection, student_id):
    connection.execute("DELETE FROM students WHERE student_id = %s", (student_id,))


def set_student_robot(connection, student_id, robot_id):
    connection.execute("UPDATE students SET robot_id = %s WHERE student_id = %s", (robot_id, student_id))


def student_of_robot(connection, robot_id):
    row = connection.execute("SELECT student_id FROM students WHERE robot_id = %s", (robot_id,)).fetchone()
    return row["student_id"] if row else None


def teaches_student(connection, teacher_id, student_id):
    return connection.execute(
        "SELECT 1 AS ok FROM class_students cs JOIN classes c ON c.class_id = cs.class_id "
        "WHERE c.teacher_account_id = %s AND cs.student_id = %s LIMIT 1", (teacher_id, student_id),
    ).fetchone() is not None


# ── Lớp học ─────────────────────────────────────────────────────────────────
_CLASS = (
    "c.class_id AS id, c.class_name AS name, c.join_code, c.teacher_account_id AS teacher_id, "
    "a.login_name AS teacher_username, c.created_at, "
    "(SELECT COUNT(*) FROM class_students cs WHERE cs.class_id = c.class_id) AS student_count "
    "FROM classes c JOIN admin_accounts a ON a.account_id = c.teacher_account_id"
)


def insert_class(connection, teacher_id, name, join_code):
    return connection.execute(
        "INSERT INTO classes (teacher_account_id, class_name, join_code) VALUES (%s, %s, %s) RETURNING class_id",
        (teacher_id, name, join_code),
    ).fetchone()["class_id"]


def get_class(connection, class_id):
    return connection.execute(f"SELECT {_CLASS} WHERE c.class_id = %s", (class_id,)).fetchone()


def classes_of_teacher(connection, teacher_id):
    return connection.execute(f"SELECT {_CLASS} WHERE c.teacher_account_id = %s ORDER BY c.class_id",
                              (teacher_id,)).fetchall()


def all_classes(connection):
    return connection.execute(f"SELECT {_CLASS} ORDER BY c.class_id").fetchall()


def class_by_code(connection, join_code):
    return connection.execute("SELECT class_id AS id, class_name AS name FROM classes WHERE join_code = %s",
                              (join_code,)).fetchone()


def code_exists(connection, join_code):
    return connection.execute("SELECT 1 AS ok FROM classes WHERE join_code = %s", (join_code,)).fetchone() is not None


def set_class_code(connection, class_id, join_code):
    connection.execute("UPDATE classes SET join_code = %s WHERE class_id = %s", (join_code, class_id))


def delete_class(connection, class_id):
    connection.execute("DELETE FROM classes WHERE class_id = %s", (class_id,))


def students_of_class(connection, class_id):
    return connection.execute(
        f"SELECT {_STUDENT} WHERE s.student_id IN (SELECT student_id FROM class_students WHERE class_id = %s) "
        "ORDER BY s.nickname", (class_id,),
    ).fetchall()


def add_to_class(connection, class_id, student_id):
    connection.execute("INSERT INTO class_students (class_id, student_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                       (class_id, student_id))


def remove_from_class(connection, class_id, student_id):
    connection.execute("DELETE FROM class_students WHERE class_id = %s AND student_id = %s", (class_id, student_id))


# ── Sự kiện theo phạm vi ────────────────────────────────────────────────────
def scoped_events(connection, scope_sql, params, limit):
    """scope_sql lọc theo bảng students s (vd 's.parent_account_id = %s'); chỉ code trong service truyền vào."""
    return connection.execute(
        "SELECT e.event_id AS id, e.occurred_at AS timestamp, e.event_kind AS event_type, "
        "e.category_label AS category_name, e.event_detail AS detail, e.duration_minutes, "
        "s.student_id, s.nickname AS student_nickname "
        "FROM learning_events e JOIN students s ON s.student_id = e.student_id "
        f"WHERE {scope_sql} ORDER BY e.event_id DESC LIMIT %s",
        (*params, limit),
    ).fetchall()
