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


# ── Bài tập: giáo viên giao theo lớp, phụ huynh nộp bài bằng chữ, giáo viên nhận xét ──
# Bảng homework_done giữ tên cũ nhưng nay là "bài nộp": answer_text, done_at (giờ nộp), teacher_feedback, reviewed_at.
_HOMEWORK = (
    "h.homework_id AS id, h.class_id, c.class_name, h.title, h.description, h.resource_url, h.due_date, h.created_at, "
    "(SELECT COUNT(*) FROM class_students cs WHERE cs.class_id = h.class_id) AS student_count, "
    "COALESCE((SELECT json_agg(json_build_object("
    "            'student_id', s.student_id, 'nickname', s.nickname, 'answer', COALESCE(d.answer_text, ''), "
    "            'submitted_at', d.done_at, 'feedback', d.teacher_feedback, 'reviewed_at', d.reviewed_at"
    "          ) ORDER BY s.nickname) FROM homework_done d "
    "          JOIN students s ON s.student_id = d.student_id "
    "          JOIN class_students cs ON cs.student_id = d.student_id AND cs.class_id = h.class_id "
    "          WHERE d.homework_id = h.homework_id), '[]'::json) AS submissions "
    "FROM homework h JOIN classes c ON c.class_id = h.class_id"
)
_ORDER = " ORDER BY h.due_date NULLS LAST, h.homework_id DESC"


def insert_homework(connection, class_id, title, description, resource_url, due_date):
    return connection.execute(
        "INSERT INTO homework (class_id, title, description, resource_url, due_date) VALUES (%s, %s, %s, %s, %s) "
        "RETURNING homework_id", (class_id, title, description, resource_url, due_date),
    ).fetchone()["homework_id"]


def get_homework(connection, homework_id):
    return connection.execute(f"SELECT c.teacher_account_id AS teacher_id, {_HOMEWORK} WHERE h.homework_id = %s",
                              (homework_id,)).fetchone()


def homework_of_class(connection, class_id):
    return connection.execute(f"SELECT {_HOMEWORK} WHERE h.class_id = %s{_ORDER}", (class_id,)).fetchall()


def homework_of_teacher(connection, teacher_id):
    return connection.execute(f"SELECT {_HOMEWORK} WHERE c.teacher_account_id = %s{_ORDER}", (teacher_id,)).fetchall()


def all_homework(connection):
    return connection.execute(f"SELECT {_HOMEWORK}{_ORDER}").fetchall()


def delete_homework(connection, homework_id):
    connection.execute("DELETE FROM homework WHERE homework_id = %s", (homework_id,))


def homework_of_student(connection, student_id):
    """Bài tập của mọi lớp bé đang học, kèm bài nộp (nếu có) và nhận xét của giáo viên. Bài chưa nộp lên đầu."""
    return connection.execute(
        "SELECT h.homework_id AS id, h.class_id, c.class_name, h.title, h.description, h.resource_url, h.due_date, "
        "h.created_at, d.answer_text AS answer, d.done_at AS submitted_at, d.teacher_feedback AS feedback, d.reviewed_at "
        "FROM homework h JOIN classes c ON c.class_id = h.class_id "
        "JOIN class_students cs ON cs.class_id = h.class_id AND cs.student_id = %s "
        "LEFT JOIN homework_done d ON d.homework_id = h.homework_id AND d.student_id = %s "
        "ORDER BY (d.done_at IS NOT NULL), h.due_date NULLS LAST, h.homework_id DESC",
        (student_id, student_id),
    ).fetchall()


def student_has_homework(connection, student_id, homework_id):
    return connection.execute(
        "SELECT 1 AS ok FROM homework h JOIN class_students cs ON cs.class_id = h.class_id "
        "WHERE h.homework_id = %s AND cs.student_id = %s", (homework_id, student_id),
    ).fetchone() is not None


def get_submission(connection, homework_id, student_id):
    return connection.execute(
        "SELECT answer_text AS answer, done_at AS submitted_at, teacher_feedback AS feedback, reviewed_at "
        "FROM homework_done WHERE homework_id = %s AND student_id = %s", (homework_id, student_id),
    ).fetchone()


def save_submission(connection, homework_id, student_id, answer):
    """Nộp mới hoặc nộp lại (chỉ khi giáo viên chưa nhận xét — service kiểm tra)."""
    connection.execute(
        "INSERT INTO homework_done (homework_id, student_id, answer_text) VALUES (%s, %s, %s) "
        "ON CONFLICT (homework_id, student_id) DO UPDATE SET answer_text = EXCLUDED.answer_text, done_at = now()",
        (homework_id, student_id, answer),
    )


def delete_submission(connection, homework_id, student_id):
    connection.execute("DELETE FROM homework_done WHERE homework_id = %s AND student_id = %s", (homework_id, student_id))


def set_feedback(connection, homework_id, student_id, feedback):
    connection.execute(
        "UPDATE homework_done SET teacher_feedback = %s, reviewed_at = now() WHERE homework_id = %s AND student_id = %s",
        (feedback, homework_id, student_id),
    )


# ── Thống kê cảnh báo của một bé ───────────────────────────────────────────
def student_stats(connection, student_id, days, timezone_name):
    """Đếm theo loại sự kiện trong `days` ngày gần nhất (theo giờ địa phương), kèm chuỗi theo từng ngày."""
    rows = connection.execute(
        "WITH d AS (SELECT generate_series((now() AT TIME ZONE %(tz)s)::date - (%(days)s - 1), "
        "                                   (now() AT TIME ZONE %(tz)s)::date, interval '1 day')::date AS day) "
        "SELECT d.day, "
        "  COUNT(e.event_id) FILTER (WHERE e.event_kind = 'TU_THE_CO') AS neck, "
        "  COUNT(e.event_id) FILTER (WHERE e.event_kind = 'TU_THE_VAI') AS shoulder, "
        "  COUNT(e.event_id) FILTER (WHERE e.event_kind = 'KHOANG_CACH_MAT') AS distance, "
        "  COUNT(e.event_id) FILTER (WHERE e.event_kind = 'MAT_TAP_TRUNG') AS attention, "
        "  COUNT(e.event_id) FILTER (WHERE e.event_kind IN ('GIAI_TOAN', 'DAY_HOC', 'THAC_MAC')) "
        "  + (SELECT COUNT(*) FROM llm_call_logs l WHERE l.student_id = %(sid)s AND l.call_source = 'edge' "
        "     AND (l.occurred_at AT TIME ZONE %(tz)s)::date = d.day) AS ai "
        "FROM d LEFT JOIN learning_events e ON e.student_id = %(sid)s "
        "  AND (e.occurred_at AT TIME ZONE %(tz)s)::date = d.day "
        "GROUP BY d.day ORDER BY d.day",
        {"tz": timezone_name, "days": days, "sid": student_id},
    ).fetchall()
    return rows


# ── Tổng quan lớp (thay dữ liệu mẫu trên dashboard giáo viên) ───────────────
def overview_students(connection, student_ids, class_ids, days, timezone_name):
    """Mỗi bé: số lần nhắc theo loại, hỏi AI, phút học, bài tập đã nộp / tổng — trong `days` ngày gần nhất.
    class_ids giới hạn bài tập tính vào (lớp đang xem); None = mọi lớp bé học."""
    return connection.execute(
        "WITH win AS (SELECT ((now() AT TIME ZONE %(tz)s)::date - (%(days)s - 1)) AS since), "
        "ev AS (SELECT e.* FROM learning_events e, win "
        "       WHERE e.student_id = ANY(%(ids)s) AND (e.occurred_at AT TIME ZONE %(tz)s)::date >= win.since), "
        "hw AS (SELECT cs.student_id, h.homework_id FROM homework h "
        "       JOIN class_students cs ON cs.class_id = h.class_id "
        "       WHERE cs.student_id = ANY(%(ids)s) AND (%(cls)s::bigint[] IS NULL OR h.class_id = ANY(%(cls)s))) "
        "SELECT s.student_id AS id, "
        "  COUNT(ev.event_id) FILTER (WHERE ev.event_kind = 'TU_THE_CO') AS neck, "
        "  COUNT(ev.event_id) FILTER (WHERE ev.event_kind = 'TU_THE_VAI') AS shoulder, "
        "  COUNT(ev.event_id) FILTER (WHERE ev.event_kind = 'KHOANG_CACH_MAT') AS distance, "
        "  COUNT(ev.event_id) FILTER (WHERE ev.event_kind = 'MAT_TAP_TRUNG') AS attention, "
        "  COUNT(ev.event_id) FILTER (WHERE ev.event_kind IN ('GIAI_TOAN', 'DAY_HOC', 'THAC_MAC')) AS ai, "
        "  COALESCE(SUM(ev.duration_minutes), 0) AS study_minutes, "
        "  MAX(ev.occurred_at) AS last_event_at, "
        "  (SELECT COUNT(*) FROM hw WHERE hw.student_id = s.student_id) AS homework_total, "
        "  (SELECT COUNT(*) FROM hw JOIN homework_done d ON d.homework_id = hw.homework_id "
        "     AND d.student_id = hw.student_id WHERE hw.student_id = s.student_id) AS homework_submitted "
        "FROM students s LEFT JOIN ev ON ev.student_id = s.student_id "
        "WHERE s.student_id = ANY(%(ids)s) GROUP BY s.student_id",
        {"tz": timezone_name, "days": days, "ids": student_ids, "cls": class_ids},
    ).fetchall()


def overview_daily(connection, student_ids, days, timezone_name):
    return connection.execute(
        "WITH d AS (SELECT generate_series((now() AT TIME ZONE %(tz)s)::date - (%(days)s - 1), "
        "                                   (now() AT TIME ZONE %(tz)s)::date, interval '1 day')::date AS day) "
        "SELECT d.day, "
        "  COUNT(e.event_id) FILTER (WHERE e.event_kind IN ('TU_THE_CO', 'TU_THE_VAI', 'KHOANG_CACH_MAT')) AS posture, "
        "  COUNT(e.event_id) FILTER (WHERE e.event_kind = 'MAT_TAP_TRUNG') AS attention, "
        "  COUNT(e.event_id) FILTER (WHERE e.event_kind IN ('GIAI_TOAN', 'DAY_HOC', 'THAC_MAC')) AS ai, "
        "  COALESCE(SUM(e.duration_minutes), 0) AS study_minutes "
        "FROM d LEFT JOIN learning_events e ON e.student_id = ANY(%(ids)s) "
        "  AND (e.occurred_at AT TIME ZONE %(tz)s)::date = d.day "
        "GROUP BY d.day ORDER BY d.day",
        {"tz": timezone_name, "days": days, "ids": student_ids},
    ).fetchall()


def overview_ai_details(connection, student_ids, days, timezone_name):
    return connection.execute(
        "SELECT e.event_detail AS detail, e.student_id FROM learning_events e "
        "WHERE e.student_id = ANY(%(ids)s) AND e.event_kind IN ('GIAI_TOAN', 'DAY_HOC', 'THAC_MAC') "
        "AND (e.occurred_at AT TIME ZONE %(tz)s)::date >= (now() AT TIME ZONE %(tz)s)::date - (%(days)s - 1)",
        {"tz": timezone_name, "days": days, "ids": student_ids},
    ).fetchall()


def student_questions(connection, student_id, limit):
    """Câu hỏi bé hỏi robot: hỏi bằng chữ (/ask-ai, lưu ở learning_events) + chụp trang vở / giọng nói
    (robot tự gọi AI rồi báo /llm-log). Log 'server' của /ask-ai trùng với learning_events nên bỏ."""
    return connection.execute(
        "SELECT * FROM ("
        "  SELECT l.occurred_at AS asked_at, 'robot' AS source, l.learning_mode AS mode, "
        "         l.question_text AS question, l.answer_text AS answer, l.call_status AS status "
        "  FROM llm_call_logs l WHERE l.student_id = %(sid)s AND l.call_source = 'edge' "
        "  UNION ALL "
        "  SELECT e.occurred_at, 'hoi_dap', e.event_kind, e.event_detail, NULL, 'ok' "
        "  FROM learning_events e WHERE e.student_id = %(sid)s AND e.event_kind IN ('GIAI_TOAN', 'DAY_HOC', 'THAC_MAC')"
        ") q ORDER BY asked_at DESC LIMIT %(limit)s",
        {"sid": student_id, "limit": limit},
    ).fetchall()
