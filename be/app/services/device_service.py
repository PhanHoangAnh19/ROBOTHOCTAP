# Tầng service: CRUD thiết bị, cấp và thu hồi token, xác thực robot.
import hmac
import secrets

from app.common.exceptions import BusinessError, require_found
from app.config import get_settings
from app.platform.crypto import token_hash
from app.repositories import device_repository as repository


def list_devices(connection, page):
    return repository.list_all(connection, page.limit, page.offset)


def get_device(connection, device_id):
    return require_found(repository.get(connection, device_id))


def create(connection, data):
    return get_device(connection, repository.insert(connection, **data))


def update(connection, device_id, data):
    get_device(connection, device_id)
    repository.update(connection, device_id, **data)
    return get_device(connection, device_id)


def delete(connection, device_id):
    get_device(connection, device_id)
    repository.delete(connection, device_id)
    return {"status": "ok"}


def issue_token(connection, device_id):
    get_device(connection, device_id)
    token = secrets.token_urlsafe(32)
    repository.set_token(connection, device_id, token_hash(token))
    return {"device_id": device_id, "token": token}


def revoke_token(connection, device_id):
    get_device(connection, device_id)
    repository.set_token(connection, device_id, None)
    return {"status": "ok"}


def authenticate(connection, token):
    device = repository.find_by_token(connection, token_hash(token))
    if not device:
        raise BusinessError("unauthorized", "Token robot không hợp lệ")
    repository.touch(connection, device["id"])
    return device


def claim_token(connection, pair_code, device_secret=None):
    """Robot tự nhận token sau khi phụ huynh ghép mã (không ai phải chép token bằng tay).

    - Mã ghép chưa có bé nào ghép -> {"status": "waiting"} (robot hỏi lại sau vài giây).
    - Đã ghép, robot chưa có token -> cấp token MỘT LẦN, robot tự lưu lại.
    - Robot đã có token -> 409: muốn cấp lại, admin bấm "Thu hồi token" ở trang Quản trị.
    """
    code = "".join(ch for ch in pair_code if ch.isalnum()).upper()
    robot = repository.claim_state(connection, code)
    if not robot or not robot["is_active"]:
        raise BusinessError("not_found", "Không tìm thấy robot với mã ghép này")
    # Robot tự đăng ký: chỉ chính robot đó (giữ bí mật) mới nhận token; mã ghép hiện trên màn hình là công khai
    if robot["register_digest"] and not (
            device_secret and hmac.compare_digest(robot["register_digest"], token_hash(device_secret))):
        raise BusinessError("not_found", "Không tìm thấy robot với mã ghép này")
    if robot["has_token"]:
        raise BusinessError("conflict", "Robot đã nhận token; muốn cấp lại hãy thu hồi token ở trang Quản trị")
    if not robot["paired"]:
        return {"status": "waiting", "token": None}
    token = secrets.token_urlsafe(32)
    if not repository.set_token_if_empty(connection, robot["id"], token_hash(token)):
        raise BusinessError("conflict", "Robot đã nhận token")
    return {"status": "ok", "token": token}


def self_register(connection, device_secret, label, provision_key):
    """Robot tự đăng ký lần đầu bật máy -> nhận mã ghép để hiện QR trên màn hình.

    Gọi lại nhiều lần (mỗi lần khởi động) vẫn trả đúng robot cũ (theo bản băm bí mật robot giữ).
    """
    settings = get_settings()
    if not settings.allow_robot_self_register:
        raise BusinessError("forbidden", "Hệ thống đang tắt chế độ robot tự đăng ký")
    expected = settings.robot_provision_key.get_secret_value()
    if expected and not hmac.compare_digest(expected, provision_key or ""):
        raise BusinessError("forbidden", "Sai khóa cài đặt robot")
    digest = token_hash(device_secret)
    robot = repository.find_by_register_digest(connection, digest)
    if not robot:
        name = "Robot " + (label.strip() if label and label.strip() else secrets.token_hex(2).upper())
        robot = repository.insert_self_registered(connection, name[:60], digest)
    if not robot["is_active"]:
        raise BusinessError("forbidden", "Robot đã bị quản trị viên tắt")
    web = settings.public_web_url.rstrip("/")
    return {
        "name": robot["name"], "pair_code": robot["pair_code"], "paired": robot["paired"],
        "pair_url": f"{web}/ghep-robot?ma={robot['pair_code']}" if web else None,
    }
