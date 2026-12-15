# Tầng schema: tài khoản đăng nhập dashboard; không bao giờ trả mật khẩu hay mã băm.
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

RoleName = Literal["admin", "giao_vien", "phu_huynh"]


class AccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    password: SecretStr = Field(min_length=8, max_length=128)
    role: RoleName


class AccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: RoleName
    is_active: bool


class AccountResponse(BaseModel):
    id: int
    username: str
    role: RoleName
    is_active: bool
