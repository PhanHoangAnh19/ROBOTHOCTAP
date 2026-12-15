# Tầng repository: thông báo, tin nhắn phụ huynh -> giáo viên và trạng thái đã đọc.
# Phạm vi nhận (ai thấy tin nào) gói trong _VISIBLE; tin "chưa đọc" gói trong _UNREAD.
_VISIBLE = """(
    a.author_account_id = %(me)s
    OR %(role)s = 'admin'
    OR a.audience = 'tat_ca'
    OR a.audience = %(role)s
    OR (a.audience IN ('lop', 'giao_vien_lop') AND %(role)s = 'giao_vien' AND c.teacher_account_id = %(me)s)
    OR (a.audience = 'lop' AND %(role)s = 'phu_huynh' AND EXISTS (
        SELECT 1 FROM class_students cs JOIN students s ON s.student_id = cs.student_id
        WHERE cs.class_id = a.class_id AND s.parent_account_id = %(me)s))
)"""
# Tin của người khác chưa đọc, hoặc tin của chính mình vừa được giáo viên trả lời mà chưa xem.
_UNREAD = """(
    (a.author_account_id <> %(me)s OR a.replied_at IS NOT NULL)
    AND NOT EXISTS (SELECT 1 FROM announcement_reads r
                    WHERE r.announcement_id = a.announcement_id AND r.account_id = %(me)s)
)"""
_FROM = "FROM announcements a LEFT JOIN classes c ON c.class_id = a.class_id "


def insert(connection, author_id, data):
    return connection.execute(
        "INSERT INTO announcements (author_account_id, audience, class_id, student_id, category, title, body, absent_date) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING announcement_id",
        (author_id, data["audience"], data["class_id"], data["student_id"], data["category"], data["title"],
         data["body"], data["absent_date"]),
    ).fetchone()["announcement_id"]


def list_visible(connection, me, role, limit, announcement_id=None):
    return connection.execute(
        "SELECT a.announcement_id AS id, a.audience, a.class_id, c.class_name, a.student_id, st.nickname AS student_nickname, "
        "a.category, a.title, a.body, a.absent_date, a.reply_text AS reply, a.replied_at, a.created_at, "
        "acc.login_name AS author_name, acc.account_role AS author_role, a.author_account_id = %(me)s AS mine, "
        f"NOT {_UNREAD} AS is_read, "
        "(a.audience = 'giao_vien_lop' AND %(role)s = 'giao_vien' AND c.teacher_account_id = %(me)s) AS can_reply "
        + _FROM
        + "JOIN admin_accounts acc ON acc.account_id = a.author_account_id "
        "LEFT JOIN students st ON st.student_id = a.student_id "
        f"WHERE {_VISIBLE} AND (%(id)s::bigint IS NULL OR a.announcement_id = %(id)s) "
        "ORDER BY a.announcement_id DESC LIMIT %(limit)s",
        {"me": me, "role": role, "limit": limit, "id": announcement_id},
    ).fetchall()


def unread_count(connection, me, role):
    return connection.execute(
        f"SELECT count(*) AS n {_FROM} WHERE {_UNREAD} AND {_VISIBLE}", {"me": me, "role": role},
    ).fetchone()["n"]


def mark_all_read(connection, me, role):
    connection.execute(
        f"INSERT INTO announcement_reads (announcement_id, account_id) SELECT a.announcement_id, %(me)s {_FROM} "
        f"WHERE {_UNREAD} AND {_VISIBLE} ON CONFLICT DO NOTHING",
        {"me": me, "role": role},
    )


def get(connection, announcement_id):
    return connection.execute(
        "SELECT a.announcement_id AS id, a.author_account_id AS author_id, a.audience, c.teacher_account_id AS teacher_id "
        + _FROM + "WHERE a.announcement_id = %s",
        (announcement_id,),
    ).fetchone()


def child_in_class(connection, parent_id, student_id, class_id):
    return connection.execute(
        "SELECT s.nickname FROM students s JOIN class_students cs ON cs.student_id = s.student_id "
        "WHERE s.student_id = %s AND s.parent_account_id = %s AND cs.class_id = %s",
        (student_id, parent_id, class_id),
    ).fetchone()


def set_reply(connection, announcement_id, author_id, reply):
    connection.execute(
        "UPDATE announcements SET reply_text = %s, replied_at = CURRENT_TIMESTAMP WHERE announcement_id = %s",
        (reply, announcement_id),
    )
    # Phụ huynh gửi tin sẽ thấy tin hiện "chưa đọc" lại khi có câu trả lời mới.
    connection.execute("DELETE FROM announcement_reads WHERE announcement_id = %s AND account_id = %s",
                       (announcement_id, author_id))


def delete(connection, announcement_id):
    connection.execute("DELETE FROM announcements WHERE announcement_id = %s", (announcement_id,))
