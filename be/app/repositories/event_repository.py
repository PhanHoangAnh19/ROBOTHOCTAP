# Tầng repository: ghi sự kiện văn bản và đọc lịch sử, kiểm tra kết nối DB.
from datetime import datetime, timedelta, timezone


def insert(connection, event_type, category_name, detail, duration=0, session_id=None):
    return connection.execute(
        "INSERT INTO learning_events (occurred_at, event_kind, category_label, event_detail, duration_minutes, session_id) "
        "VALUES (clock_timestamp(), %s, %s, %s, %s, %s) RETURNING event_id",
        (event_type, category_name, detail, duration, session_id),
    ).fetchone()["event_id"]


def get_recent_session_turns(connection, session_id, limit=5, within_minutes=30):
    if not session_id:
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=within_minutes)
    rows = connection.execute(
        "SELECT event_detail FROM learning_events "
        "WHERE session_id = %s AND occurred_at >= %s "
        "ORDER BY event_id DESC LIMIT %s",
        (session_id, cutoff, limit * 2),
    ).fetchall()

    turns = []
    for row in reversed(rows):
        detail = row["event_detail"] if isinstance(row, dict) else row[0]
        if not detail or detail.startswith("[Chế độ Offline]") or "➔ Đáp: [Chế độ Offline]" in detail:
            continue
        if detail.startswith("Hỏi: ") and " ➔ Đáp: " in detail:
            q_part, a_part = detail[len("Hỏi: "):].split(" ➔ Đáp: ", 1)
            if a_part.startswith("[Chế độ Offline]") or a_part.startswith("HTTP_") or a_part.startswith("ERR:"):
                continue
            turns.append({"question": q_part, "answer": a_part})

    return turns[-limit:]


def latest(connection):
    return connection.execute(
        "SELECT event_id AS id, occurred_at AS timestamp, event_kind AS event_type, "
        "category_label AS category_name, event_detail AS detail, duration_minutes "
        "FROM learning_events ORDER BY event_id DESC LIMIT 50"
    ).fetchall()


def ping(connection):
    return connection.execute("SELECT 1 AS alive").fetchone()["alive"] == 1
