# Tầng route: đăng nhập, phụ huynh tự đăng ký, đăng xuất và đổi refresh token.
from fastapi import APIRouter

from app.api.dependencies import Admin, Connection
from app.common.response import response
from app.schemas.auth import LoginPayload, MeResponse, RefreshPayload, RegisterPayload, TokenResponse
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginPayload, connection: Connection):
    return response(auth_service.login(connection, payload.username, payload.password.get_secret_value()))


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshPayload, connection: Connection):
    return response(auth_service.refresh(connection, payload.refresh_token))


@router.post("/logout")
def logout(connection: Connection, admin: Admin):
    return response(auth_service.logout(connection, admin["session_id"]))


@router.get("/me", response_model=MeResponse)
def me(admin: Admin):
    return response(auth_service.me(admin))


@router.post("/register", response_model=TokenResponse)
def register(payload: RegisterPayload, connection: Connection):
    return response(auth_service.register(connection, payload.username, payload.password.get_secret_value(),
                                          payload.invite_code))
