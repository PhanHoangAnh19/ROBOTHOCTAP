# Tầng schema: dữ liệu đăng nhập, refresh và phản hồi token quản trị.
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class LoginPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1)
    password: SecretStr


class RefreshPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: str


class MeResponse(BaseModel):
    id: int
    username: str
    role: Literal["admin", "giao_vien", "phu_huynh"]


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RegisterPayload(BaseModel):
    """Tự đăng ký: chỉ tên đăng nhập + mật khẩu, không thu tên thật / số điện thoại / ảnh.
    Có mã mời (admin gửi link) -> tài khoản giáo viên; không có -> tài khoản phụ huynh."""
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    password: SecretStr = Field(min_length=8, max_length=128)
    invite_code: str | None = Field(default=None, min_length=8, max_length=64)
