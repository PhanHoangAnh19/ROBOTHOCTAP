# Tầng schema: khuôn dữ liệu robot và token, không trả bản băm bí mật.
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DevicePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    description: str = ""
    is_active: bool = True


class DeviceResponse(DevicePayload):
    id: int
    created_at: datetime
    pair_code: str | None = None
    student_nickname: str | None = None  # bé đang dùng robot này (nếu đã ghép)
    has_token: bool = False  # đã cấp token (không trả token / bản băm)
    last_seen_at: datetime | None = None  # lần cuối robot gọi API bằng token


class DeviceTokenResponse(BaseModel):
    device_id: int
    token: str


class ClaimPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pair_code: str = Field(min_length=4, max_length=16, pattern=r"^[A-Za-z0-9 -]+$")


class ClaimResponse(BaseModel):
    status: Literal["waiting", "ok"]
    token: str | None = None
