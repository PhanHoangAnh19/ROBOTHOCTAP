# Tầng service: nhận log LLM từ robot và trả lịch sử cho trang "AI & chi phí" của dashboard.
from app.common.timeutil import legacy_timestamp
from app.config import get_settings
from app.repositories import llm_log_repository as repository


def record(connection, source, *, session_id=None, **fields):
    repository.insert(connection, source, session_id=session_id, **fields)
    return {"status": "ok"}


def receive_from_edge(connection, data, robot_id=None):
    return record(connection, "edge", **data, robot_id=robot_id)


def history(connection, page):
    rows = repository.latest(connection, page.limit, page.offset)
    timezone_name = get_settings().timezone
    for row in rows:
        row["timestamp"] = legacy_timestamp(row["timestamp"], timezone_name)
        if row["cost_usd"] is not None:
            row["cost_usd"] = float(row["cost_usd"])
    return {"logs": rows}
