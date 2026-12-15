# Tầng route: admin tạo, đổi vai trò, khóa/mở khóa tài khoản giáo viên và phụ huynh.
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import Connection, Page, require_roles
from app.common.response import response
from app.schemas.accounts import AccountCreate, AccountResponse, AccountUpdate
from app.services import account_service

router = APIRouter(prefix="/accounts", tags=["accounts"])
AdminOnly = Annotated[dict, Depends(require_roles("admin"))]


@router.get("", response_model=list[AccountResponse])
def list_accounts(connection: Connection, page: Page, admin: AdminOnly):
    return response(account_service.list_accounts(connection, page))


@router.post("", response_model=AccountResponse)
def create(payload: AccountCreate, connection: Connection, admin: AdminOnly):
    data = {"username": payload.username, "password": payload.password.get_secret_value(), "role": payload.role}
    return response(account_service.create(connection, data))


@router.put("/{account_id}", response_model=AccountResponse)
def update(account_id: int, payload: AccountUpdate, connection: Connection, admin: AdminOnly):
    return response(account_service.update(connection, account_id, payload.model_dump(), admin))
