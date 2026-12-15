# Tầng schema: thông báo / tin nhắn chỉ có chữ (không ảnh); loại tin và đối tượng nhận cố định.
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.guards import TextNoImage

Category = Literal["nghi_hoc", "day_bu", "hoc_online", "bai_tap", "khac", "xin_nghi"]
# giao_vien_lop: phụ huynh gửi cho giáo viên của lớp con đang học
# rieng: giáo viên / admin gửi riêng cho phụ huynh một bé
Audience = Literal["lop", "tat_ca", "giao_vien", "phu_huynh", "giao_vien_lop", "rieng"]


class AnnouncementPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Category
    audience: Audience = "lop"
    class_id: int | None = None
    student_id: int | None = None
    absent_date: date | None = None
    title: Annotated[TextNoImage, Field(min_length=1, max_length=120, pattern=r"\S")]
    body: Annotated[TextNoImage, Field(max_length=2000)] = ""


class ReplyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply: Annotated[TextNoImage, Field(min_length=1, max_length=1000, pattern=r"\S")]


class AnnouncementResponse(BaseModel):
    id: int
    category: Category
    audience: Audience
    class_id: int | None
    class_name: str | None
    student_id: int | None
    student_nickname: str | None
    absent_date: date | None
    title: str
    body: str
    reply: str | None
    replied_at: datetime | None
    author_name: str
    author_role: str
    created_at: datetime
    mine: bool
    is_read: bool
    can_reply: bool


class UnreadResponse(BaseModel):
    unread: int
