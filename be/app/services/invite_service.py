# Tầng service: mã mời giáo viên. Admin tạo link mời (hạn 1–30 ngày, dùng một lần) và gửi cho giáo viên;
# giáo viên mở link, tự đặt tên + mật khẩu, tài khoản tạo ra có vai trò giáo viên. Admin không cần biết mật khẩu.
import secrets

from app.common.exceptions import BusinessError
from app.platform.crypto import token_hash
from app.repositories import invite_repository as repo

INVALID = "Link mời không hợp lệ, đã được dùng hoặc đã hết hạn. Hãy xin admin link mới."


def create(connection, session, note, days):
    code = secrets.token_urlsafe(12)
    invite_id = repo.insert(connection, token_hash(code), note.strip(), days, session["account_id"])
    return {**repo.get(connection, invite_id), "code": code}


def list_invites(connection):
    return repo.list_all(connection)


def delete(connection, invite_id):
    if not repo.get(connection, invite_id):
        raise BusinessError("not_found", "Không tìm thấy bản ghi")
    repo.delete(connection, invite_id)
    return {"status": "deleted"}


def check(connection, code):
    row = repo.find_active(connection, token_hash(code))
    return {"valid": row is not None, "role": "giao_vien" if row else None, "expires_at": row["expires_at"] if row else None}


def take(connection, code):
    """Trong giao dịch đăng ký: lấy mã mời còn hiệu lực hoặc báo lỗi."""
    row = repo.take(connection, token_hash(code))
    if not row:
        raise BusinessError("invalid", INVALID)
    return row["id"]
