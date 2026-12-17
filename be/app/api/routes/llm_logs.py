# Tầng route: robot báo log LLM (POST /llm-log) và dashboard đọc lịch sử (GET /llm-logs).
from fastapi import APIRouter

from typing import Annotated

from fastapi import Depends

from app.api.dependencies import Connection, Page, get_current_device
from app.common.response import response
from app.schemas.llm_logs import LlmLogAck, LlmLogPayload, LlmLogsResponse
from app.services import llm_log_service

router = APIRouter(tags=["llm-logs"])
# /api/v1/llm-log: robot gửi kèm token -> câu hỏi gắn với bé đang dùng robot (phụ huynh xem được).
device_router = APIRouter(tags=["llm-logs"])
Device = Annotated[dict, Depends(get_current_device)]
history_router = APIRouter(tags=["llm-logs"])


@router.post("/llm-log", response_model=LlmLogAck)
def post_llm_log(payload: LlmLogPayload, connection: Connection):
    return response(llm_log_service.receive_from_edge(connection, payload.model_dump()))


@history_router.get("/llm-logs", response_model=LlmLogsResponse)
def get_llm_logs(connection: Connection, page: Page):
    return response(llm_log_service.history(connection, page))


@device_router.post("/llm-log", response_model=LlmLogAck)
def post_device_llm_log(payload: LlmLogPayload, connection: Connection, device: Device):
    return response(llm_log_service.receive_from_edge(connection, payload.model_dump(), robot_id=device["id"]))
