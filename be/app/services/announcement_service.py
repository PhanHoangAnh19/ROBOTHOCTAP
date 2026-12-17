# Tầng service: thông báo và tin nhắn.
# - Giáo viên gửi thông báo cho lớp của mình hoặc riêng phụ huynh một bé trong lớp;
#   admin gửi cho tất cả / giáo viên / phụ huynh / một lớp / riêng phụ huynh một bé.
# - Tài khoản tạo sau một thông báo thì không nhận thông báo cũ đó.
# - Phụ huynh gửi đơn xin nghỉ học / tin nhắn cho giáo viên của lớp con đang học; giáo viên lớp đó trả lời.
# Không thuộc quyền -> 404 (không lộ tin / lớp / bé có tồn tại hay không).
from app.common.exceptions import BusinessError
from app.repositories import announcement_repository as repo
from app.repositories import family_repository

_NOT_FOUND = "Không tìm thấy bản ghi"
_PARENT_CATEGORIES = ("xin_nghi", "khac")


def _one(connection, session, announcement_id):
    return repo.list_visible(connection, session["account_id"], session["role"], 1, announcement_id)[0]


def list_announcements(connection, session, limit):
    return repo.list_visible(connection, session["account_id"], session["role"], limit)


def unread(connection, session):
    return {"unread": repo.unread_count(connection, session["account_id"], session["role"])}


def mark_read(connection, session):
    repo.mark_all_read(connection, session["account_id"], session["role"])
    return {"unread": 0}


def _check_parent_message(connection, session, data):
    if data["audience"] != "giao_vien_lop":
        raise BusinessError("forbidden", "Phụ huynh chỉ gửi tin nhắn cho giáo viên của lớp con đang học")
    if data["category"] not in _PARENT_CATEGORIES:
        raise BusinessError("invalid", "Phụ huynh chỉ gửi đơn xin nghỉ học hoặc tin nhắn")
    if data["class_id"] is None or data["student_id"] is None:
        raise BusinessError("invalid", "Chọn con và lớp")
    if data["category"] == "xin_nghi" and data["absent_date"] is None:
        raise BusinessError("invalid", "Chọn ngày xin nghỉ")
    if not repo.child_in_class(connection, session["account_id"], data["student_id"], data["class_id"]):
        raise BusinessError("not_found", _NOT_FOUND)
    if data["category"] != "xin_nghi":
        data["absent_date"] = None


def _check_staff_announcement(connection, session, data):
    if data["category"] == "xin_nghi" or data["audience"] == "giao_vien_lop":
        raise BusinessError("invalid", "Đơn xin nghỉ học do phụ huynh gửi")
    data["absent_date"] = None
    if data["audience"] == "rieng":
        # Gửi riêng phụ huynh một bé: giáo viên chỉ chọn được bé trong lớp mình, admin chọn bé bất kỳ.
        if data["student_id"] is None:
            raise BusinessError("invalid", "Chọn bé để gửi riêng cho phụ huynh")
        found = (repo.student_exists(connection, data["student_id"]) if session["role"] == "admin"
                 else repo.teacher_student(connection, session["account_id"], data["student_id"]))
        if not found:
            raise BusinessError("not_found", _NOT_FOUND)
        data["class_id"] = None
        return
    data["student_id"] = None
    if data["audience"] == "lop":
        if data["class_id"] is None:
            raise BusinessError("invalid", "Chọn lớp nhận thông báo")
        klass = family_repository.get_class(connection, data["class_id"])
        if not klass or (session["role"] == "giao_vien" and klass["teacher_id"] != session["account_id"]):
            raise BusinessError("not_found", _NOT_FOUND)
    elif session["role"] != "admin":
        raise BusinessError("forbidden", "Giáo viên chỉ gửi thông báo cho lớp của mình")
    else:
        data["class_id"] = None


def create(connection, session, data):
    data = {**data, "title": data["title"].strip(), "body": data["body"].strip()}
    if session["role"] == "phu_huynh":
        _check_parent_message(connection, session, data)
    else:
        _check_staff_announcement(connection, session, data)
    return _one(connection, session, repo.insert(connection, session["account_id"], data))


def reply(connection, session, announcement_id, text):
    row = repo.get(connection, announcement_id)
    if not row or row["audience"] != "giao_vien_lop" or row["teacher_id"] != session["account_id"]:
        raise BusinessError("not_found", _NOT_FOUND)
    repo.set_reply(connection, announcement_id, row["author_id"], text.strip())
    return _one(connection, session, announcement_id)


def delete(connection, session, announcement_id):
    row = repo.get(connection, announcement_id)
    if not row or not (row["author_id"] == session["account_id"] or session["role"] == "admin"):
        raise BusinessError("not_found", _NOT_FOUND)
    repo.delete(connection, announcement_id)
    return {"status": "deleted"}
