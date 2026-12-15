# Tầng service: phụ huynh quản lý hồ sơ con, ghép robot, cho con vào lớp bằng mã lớp; giáo viên quản lý lớp.
# Quy tắc riêng tư: phụ huynh chỉ thấy con mình, giáo viên chỉ thấy bé trong lớp mình; không thuộc quyền -> 404
# (không tiết lộ bé / lớp đó có tồn tại hay không).
import secrets

from app.common.exceptions import BusinessError
from app.common.timeutil import legacy_timestamp
from app.config import get_settings
from app.repositories import device_repository
from app.repositories import family_repository as repo

_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_NOT_FOUND = "Không tìm thấy bản ghi"
_AI_TYPES = ("GIAI_TOAN", "DAY_HOC", "THAC_MAC")
_POSTURE_TYPES = ("TU_THE_CO", "TU_THE_VAI", "KHOANG_CACH_MAT")


def _normalize_code(code):
    return "".join(ch for ch in code if ch.isalnum()).upper()


def _new_join_code(connection):
    for _ in range(10):
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
        if not repo.code_exists(connection, code):
            return code
    raise BusinessError("conflict", "Không tạo được mã lớp, thử lại")


def _public_student(row, role):
    data = {k: row[k] for k in ("id", "nickname", "grade", "classes", "created_at")}
    data["robot"] = {"id": row["robot_id"], "name": row["robot_name"]} if row["robot_id"] else None
    return data


# ── Hồ sơ con ───────────────────────────────────────────────────────────────
def list_students(connection, session):
    role, me = session["role"], session["account_id"]
    rows = (repo.students_of_parent(connection, me) if role == "phu_huynh"
            else repo.students_of_teacher(connection, me) if role == "giao_vien"
            else repo.all_students(connection))
    return [_public_student(r, role) for r in rows]


def _own_student(connection, session, student_id):
    row = repo.get_student(connection, student_id)
    if not row or row["parent_id"] != session["account_id"]:
        raise BusinessError("not_found", _NOT_FOUND)
    return row


def create_student(connection, session, data):
    student_id = repo.insert_student(connection, session["account_id"], data["nickname"].strip(), data["grade"])
    return _public_student(repo.get_student(connection, student_id), session["role"])


def update_student(connection, session, student_id, data):
    _own_student(connection, session, student_id)
    repo.update_student(connection, student_id, data["nickname"].strip(), data["grade"])
    return _public_student(repo.get_student(connection, student_id), session["role"])


def delete_student(connection, session, student_id):
    _own_student(connection, session, student_id)
    repo.delete_student(connection, student_id)
    return {"status": "ok"}


def link_robot(connection, session, student_id, pair_code):
    _own_student(connection, session, student_id)
    robot = device_repository.find_by_pair_code(connection, _normalize_code(pair_code))
    if not robot or not robot["is_active"]:
        raise BusinessError("invalid", "Mã ghép robot không đúng hoặc robot đang bị tắt")
    owner = repo.student_of_robot(connection, robot["id"])
    if owner is not None and owner != student_id:
        raise BusinessError("conflict", "Robot này đang được ghép với một bé khác")
    repo.set_student_robot(connection, student_id, robot["id"])
    return _public_student(repo.get_student(connection, student_id), session["role"])


def unlink_robot(connection, session, student_id):
    _own_student(connection, session, student_id)
    repo.set_student_robot(connection, student_id, None)
    return _public_student(repo.get_student(connection, student_id), session["role"])


def join_class(connection, session, student_id, join_code):
    _own_student(connection, session, student_id)
    klass = repo.class_by_code(connection, _normalize_code(join_code))
    if not klass:
        raise BusinessError("invalid", "Mã lớp không đúng, kiểm tra lại với giáo viên")
    repo.add_to_class(connection, klass["id"], student_id)
    return _public_student(repo.get_student(connection, student_id), session["role"])


def leave_class(connection, session, student_id, class_id):
    """Phụ huynh rút con khỏi lớp, hoặc giáo viên của lớp / admin xóa bé khỏi lớp."""
    role, me = session["role"], session["account_id"]
    student, klass = repo.get_student(connection, student_id), repo.get_class(connection, class_id)
    allowed = student and klass and (
        role == "admin" or (role == "phu_huynh" and student["parent_id"] == me)
        or (role == "giao_vien" and klass["teacher_id"] == me))
    if not allowed:
        raise BusinessError("not_found", _NOT_FOUND)
    repo.remove_from_class(connection, class_id, student_id)
    return {"status": "ok"}


# ── Lớp học (giáo viên) ─────────────────────────────────────────────────────
def _public_class(row):
    return {k: row[k] for k in ("id", "name", "join_code", "teacher_username", "student_count", "created_at")}


def list_classes(connection, session):
    rows = (repo.all_classes(connection) if session["role"] == "admin"
            else repo.classes_of_teacher(connection, session["account_id"]))
    return [_public_class(r) for r in rows]


def _own_class(connection, session, class_id):
    row = repo.get_class(connection, class_id)
    if not row or (session["role"] != "admin" and row["teacher_id"] != session["account_id"]):
        raise BusinessError("not_found", _NOT_FOUND)
    return row


def create_class(connection, session, data):
    class_id = repo.insert_class(connection, session["account_id"], data["name"].strip(), _new_join_code(connection))
    return _public_class(repo.get_class(connection, class_id))


def new_class_code(connection, session, class_id):
    _own_class(connection, session, class_id)
    repo.set_class_code(connection, class_id, _new_join_code(connection))
    return _public_class(repo.get_class(connection, class_id))


def delete_class(connection, session, class_id):
    _own_class(connection, session, class_id)
    repo.delete_class(connection, class_id)
    return {"status": "ok"}


def class_students(connection, session, class_id):
    _own_class(connection, session, class_id)
    return [_public_student(r, session["role"]) for r in repo.students_of_class(connection, class_id)]


# ── Sự kiện của các bé trong phạm vi ────────────────────────────────────────
def student_events(connection, session, student_id=None, limit=50):
    role, me = session["role"], session["account_id"]
    if role == "phu_huynh":
        scope, params = "s.parent_account_id = %s", [me]
    elif role == "giao_vien":
        scope = ("s.student_id IN (SELECT cs.student_id FROM class_students cs "
                 "JOIN classes c ON c.class_id = cs.class_id WHERE c.teacher_account_id = %s)")
        params = [me]
    else:
        scope, params = "TRUE", []
    if student_id is not None:
        scope, params = f"({scope}) AND s.student_id = %s", [*params, student_id]
    rows = repo.scoped_events(connection, scope, params, limit)
    timezone_name = get_settings().timezone
    for row in rows:
        row["timestamp"] = legacy_timestamp(row["timestamp"], timezone_name)
    summary = {
        "total_study_minutes": sum(r["duration_minutes"] for r in rows),
        "posture_warnings": sum(r["event_type"] in _POSTURE_TYPES for r in rows),
        "attention_warnings": sum(r["event_type"] == "MAT_TAP_TRUNG" for r in rows),
        "ai_interactions": sum(r["event_type"] in _AI_TYPES for r in rows),
    }
    return {"summary": summary, "events": rows}
