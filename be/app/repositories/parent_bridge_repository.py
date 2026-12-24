# Tầng repository: quyền theo robot, hàng đợi lời nhắn và báo cáo tổng hợp.
from psycopg.types.json import Jsonb


_MESSAGE_FIELDS = "message_id::text AS id, sender_label, content, created_at"
_REPORT_FIELDS = (
    "session_id, report_type, duration_minutes, posture_alerts, drowsy_alerts, distracted_alerts, "
    "water_breaks, eye_breaks, study_turns, pages_read, subjects_studied, health_flags, "
    "needs_parent_attention, summary_text"
)


def lock_robot(connection, robot_id):
    return connection.execute(
        "SELECT robot_id FROM robots WHERE robot_id = %s FOR KEY SHARE", (robot_id,),
    ).fetchone()


def lock_parent_assignment(connection, robot_id, parent_id):
    return connection.execute(
        "SELECT student_id FROM students WHERE robot_id = %s AND parent_account_id = %s FOR SHARE",
        (robot_id, parent_id),
    ).fetchone()


def insert_message(connection, robot_id, sender_label, content):
    return connection.execute(
        "INSERT INTO parent_messages (robot_id, sender_label, content) VALUES (%s, %s, %s) "
        f"RETURNING {_MESSAGE_FIELDS}, status",
        (robot_id, sender_label, content),
    ).fetchone()


def pending_messages(connection, robot_id):
    return connection.execute(
        f"SELECT {_MESSAGE_FIELDS} FROM parent_messages WHERE robot_id = %s AND status = 'PENDING' "
        "ORDER BY created_at, message_id LIMIT 5",
        (robot_id,),
    ).fetchall()


def acknowledge_message(connection, robot_id, message_id):
    return connection.execute(
        "UPDATE parent_messages SET status = 'DELIVERED', delivered_at = COALESCE(delivered_at, clock_timestamp()) "
        "WHERE robot_id = %s AND message_id = %s AND status IN ('PENDING', 'DELIVERED') "
        "RETURNING message_id::text AS id, delivered_at",
        (robot_id, message_id),
    ).fetchone()


def insert_report(connection, robot_id, data):
    return connection.execute(
        f"INSERT INTO parent_reports (robot_id, {_REPORT_FIELDS}) VALUES ("
        "%(robot_id)s, %(session_id)s, %(report_type)s, %(duration_minutes)s, %(posture_alerts)s, "
        "%(drowsy_alerts)s, %(distracted_alerts)s, %(water_breaks)s, %(eye_breaks)s, %(study_turns)s, "
        "%(pages_read)s, %(subjects_studied)s, %(health_flags)s, %(needs_parent_attention)s, %(summary_text)s) "
        "RETURNING report_id::text AS id",
        {**data, "robot_id": robot_id, "subjects_studied": Jsonb(data["subjects_studied"]),
         "health_flags": Jsonb(data["health_flags"])},
    ).fetchone()


def latest_reports(connection, robot_id, limit):
    return connection.execute(
        f"SELECT report_id::text AS id, {_REPORT_FIELDS}, created_at FROM parent_reports WHERE robot_id = %s "
        "ORDER BY created_at DESC, report_id DESC LIMIT %s",
        (robot_id, limit),
    ).fetchall()
