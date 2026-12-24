# Tầng service: giới hạn quyền phụ huynh theo ghép robot và xử lý lời nhắn, báo cáo.
from app.common.exceptions import require_found
from app.repositories import parent_bridge_repository as repo


def _require_robot_access(connection, session, robot_id):
    require_found(repo.lock_robot(connection, robot_id))
    if session["role"] == "phu_huynh":
        # Giữ liên kết đến hết request để quyền không đổi giữa bước kiểm tra và thao tác.
        require_found(repo.lock_parent_assignment(connection, robot_id, session["account_id"]))


def create_message(connection, session, robot_id, data):
    _require_robot_access(connection, session, robot_id)
    return repo.insert_message(connection, robot_id, **data)


def pending_messages(connection, robot_id):
    return {"items": repo.pending_messages(connection, robot_id)}


def acknowledge_message(connection, robot_id, message_id):
    message = require_found(repo.acknowledge_message(connection, robot_id, message_id))
    return {"status": "ok", **message}


def create_report(connection, robot_id, data):
    # Client AI gửi cả phần lẻ, bảng lưu số phút đã học trọn.
    report = {**data, "duration_minutes": int(data["duration_minutes"])}
    return repo.insert_report(connection, robot_id, report)


def latest_reports(connection, session, robot_id, limit):
    _require_robot_access(connection, session, robot_id)
    return {"items": repo.latest_reports(connection, robot_id, limit)}
