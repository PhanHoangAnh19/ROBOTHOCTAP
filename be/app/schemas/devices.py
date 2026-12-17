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
    self_registered: bool = False  # robot tự đăng ký (hiện QR trên màn hình), không do admin tạo tay


class DeviceTokenResponse(BaseModel):
    device_id: int
    token: str


class ClaimPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pair_code: str = Field(min_length=4, max_length=16, pattern=r"^[A-Za-z0-9 -]+$")
    device_secret: str | None = Field(default=None, min_length=32, max_length=128)  # robot tự đăng ký


class ClaimResponse(BaseModel):
    status: Literal["waiting", "ok"]
    token: str | None = None


class RegisterPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Bí mật robot tự sinh lần đầu bật máy (lưu trong ai/.robot_identity); backend chỉ giữ bản băm.
    device_secret: str = Field(min_length=32, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    label: str = Field(default="", max_length=40, pattern=r"^[\w .-]*$")


class RegisterResponse(BaseModel):
    name: str
    pair_code: str
    paired: bool
    pair_url: str | None  # link cho mã QR, nếu backend biết địa chỉ web (PUBLIC_WEB_URL)
