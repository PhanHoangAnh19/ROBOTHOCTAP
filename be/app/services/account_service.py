# Tầng service: admin tạo và quản lý tài khoản giáo viên / phụ huynh (thay cho tự đăng ký công khai).
from app.common.exceptions import BusinessError, require_found
from app.repositories import admin_user_repository as repository
from app.services import auth_service


def list_accounts(connection, page):
    return repository.list_accounts(connection, page.limit, page.offset)


def create(connection, data):
    account_id = auth_service.seed_admin(connection, data["username"].strip(), data["password"], data["role"])
    return repository.get_account(connection, account_id)


def update(connection, account_id, data, current_session):
    account = require_found(repository.get_account(connection, account_id))
    losing_admin = account["role"] == "admin" and account["is_active"] and (
        data["role"] != "admin" or not data["is_active"])
    if losing_admin and account_id == current_session["account_id"]:
        raise BusinessError("invalid", "Không thể tự khóa hoặc tự hạ quyền tài khoản đang đăng nhập")
    if losing_admin and repository.count_active_admins(connection) <= 1:
        raise BusinessError("invalid", "Phải còn ít nhất một quản trị viên đang hoạt động")
    repository.update_account(connection, account_id, data["role"], data["is_active"])
    # Khóa tài khoản: các phiên đang mở bị chặn ngay (authenticate kiểm tra is_active ở mỗi request).
    return repository.get_account(connection, account_id)
