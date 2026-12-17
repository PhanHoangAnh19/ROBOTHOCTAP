# Tầng route: thông báo. Mọi vai trò đọc tin gửi tới mình; giáo viên / admin viết thông báo;
# phụ huynh gửi đơn xin nghỉ học / tin nhắn cho giáo viên của lớp con, giáo viên trả lời.
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import Connection, require_roles
from app.common.response import response
from app.schemas.announcements import AnnouncementPayload, AnnouncementResponse, ReplyPayload, UnreadResponse
from app.schemas.family import StatusResponse
from app.services import announcement_service as service

router = APIRouter(prefix="/announcements", tags=["announcements"])

Anyone = Annotated[dict, Depends(require_roles("admin", "giao_vien", "phu_huynh"))]
Teacher = Annotated[dict, Depends(require_roles("giao_vien"))]


@router.get("", response_model=list[AnnouncementResponse])
def list_announcements(connection: Connection, session: Anyone, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    return response(service.list_announcements(connection, session, limit))


@router.get("/unread-count", response_model=UnreadResponse)
def unread_count(connection: Connection, session: Anyone):
    return response(service.unread(connection, session))


@router.post("/read", response_model=UnreadResponse)
def mark_read(connection: Connection, session: Anyone):
    return response(service.mark_read(connection, session))


@router.post("", response_model=AnnouncementResponse)
def create_announcement(payload: AnnouncementPayload, connection: Connection, session: Anyone):
    return response(service.create(connection, session, payload.model_dump()))


@router.delete("/{announcement_id}", response_model=StatusResponse)
def delete_announcement(announcement_id: int, connection: Connection, session: Anyone):
    return response(service.delete(connection, session, announcement_id))


@router.put("/{announcement_id}/reply", response_model=AnnouncementResponse)
def reply_message(announcement_id: int, payload: ReplyPayload, connection: Connection, session: Teacher):
    return response(service.reply(connection, session, announcement_id, payload.reply))
