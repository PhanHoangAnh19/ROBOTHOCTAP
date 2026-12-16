# Tầng schema: mã mời giáo viên. Mã rõ chỉ trả về một lần lúc tạo.
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class InvitePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(default="", max_length=60)
    days: int = Field(default=7, ge=1, le=30)


class InviteResponse(BaseModel):
    id: int
    note: str
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None
    used_by_username: str | None
    status: Literal["active", "used", "expired"]


class InviteCreated(InviteResponse):
    code: str


class InviteCheck(BaseModel):
    valid: bool
    role: Literal["giao_vien"] | None
    expires_at: datetime | None
