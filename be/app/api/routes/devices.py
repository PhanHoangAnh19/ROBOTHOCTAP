# Tầng route: CRUD thiết bị và quản lý token robot dành cho admin.
from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.api.dependencies import Connection, Page, get_current_device, require_roles
from app.common.response import response
from app.schemas.devices import (
    ClaimPayload, ClaimResponse, DevicePayload, DeviceResponse, DeviceTokenResponse, RegisterPayload, RegisterResponse,
)
from app.services import device_service

router = APIRouter(prefix="/devices", tags=["devices"], dependencies=[Depends(require_roles("admin"))])
# Robot tự nhận token bằng mã ghép (không cần đăng nhập): chỉ được cấp sau khi phụ huynh đã ghép, và chỉ một lần.
claim_router = APIRouter(prefix="/devices", tags=["devices"])


@claim_router.post("/claim", response_model=ClaimResponse)
def claim(payload: ClaimPayload, connection: Connection):
    return response(device_service.claim_token(connection, payload.pair_code, payload.device_secret))


@claim_router.post("/register", response_model=RegisterResponse)
def register(payload: RegisterPayload, connection: Connection,
             x_provision_key: Annotated[str | None, Header()] = None):
    """Robot tự đăng ký lần đầu bật máy, nhận mã ghép để hiện mã QR trên màn hình (không cần đăng nhập)."""
    return response(device_service.self_register(connection, payload.device_secret, payload.label, x_provision_key))


@claim_router.post("/heartbeat")
def heartbeat(connection: Connection, device: Annotated[dict, Depends(get_current_device)]):
    """Robot báo "đang chạy" mỗi 60 giây (token hợp lệ -> ghi last_seen_at); không gửi dữ liệu gì khác."""
    return response({"status": "ok"})


@router.get("", response_model=list[DeviceResponse])
def list_devices(connection: Connection, page: Page):
    return response(device_service.list_devices(connection, page))


@router.post("", response_model=DeviceResponse)
def create(payload: DevicePayload, connection: Connection):
    return response(device_service.create(connection, payload.model_dump()))


@router.get("/{device_id}", response_model=DeviceResponse)
def get_device(device_id: int, connection: Connection):
    return response(device_service.get_device(connection, device_id))


@router.put("/{device_id}", response_model=DeviceResponse)
def update(device_id: int, payload: DevicePayload, connection: Connection):
    return response(device_service.update(connection, device_id, payload.model_dump()))


@router.delete("/{device_id}")
def delete(device_id: int, connection: Connection):
    return response(device_service.delete(connection, device_id))


@router.post("/{device_id}/token", response_model=DeviceTokenResponse)
def issue_token(device_id: int, connection: Connection):
    return response(device_service.issue_token(connection, device_id))


@router.delete("/{device_id}/token")
def revoke_token(device_id: int, connection: Connection):
    return response(device_service.revoke_token(connection, device_id))
