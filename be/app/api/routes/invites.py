# Tầng route: mã mời giáo viên. Admin tạo / xem / xóa; trang đăng ký kiểm tra mã (không cần đăng nhập).
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import Connection, require_roles
from app.common.response import response
from app.schemas.family import StatusResponse
from app.schemas.invites import InviteCheck, InviteCreated, InvitePayload, InviteResponse
from app.services import invite_service as service

router = APIRouter(prefix="/invites", tags=["invites"])
Admin = Annotated[dict, Depends(require_roles("admin"))]


@router.get("/check", response_model=InviteCheck)
def check(connection: Connection, code: Annotated[str, Query(min_length=8, max_length=64)]):
    return response(service.check(connection, code))


@router.get("", response_model=list[InviteResponse])
def list_invites(connection: Connection, session: Admin):
    return response(service.list_invites(connection))


@router.post("", response_model=InviteCreated)
def create(payload: InvitePayload, connection: Connection, session: Admin):
    return response(service.create(connection, session, payload.note, payload.days))


@router.delete("/{invite_id}", response_model=StatusResponse)
def delete(invite_id: int, connection: Connection, session: Admin):
    return response(service.delete(connection, invite_id))
