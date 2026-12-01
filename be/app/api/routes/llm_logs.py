# Tầng route: robot báo log LLM (POST /llm-log) và dashboard đọc lịch sử (GET /llm-logs).
from fastapi import APIRouter

from app.api.dependencies import Connection, Page
from app.common.response import response
from app.schemas.llm_logs import LlmLogAck, LlmLogPayload, LlmLogsResponse
from app.services import llm_log_service

router = APIRouter(tags=["llm-logs"])
history_router = APIRouter(tags=["llm-logs"])


@router.post("/llm-log", response_model=LlmLogAck)
def post_llm_log(payload: LlmLogPayload, connection: Connection):
    return response(llm_log_service.receive_from_edge(connection, payload.model_dump()))


@history_router.get("/llm-logs", response_model=LlmLogsResponse)
def get_llm_logs(connection: Connection, page: Page):
    return response(llm_log_service.history(connection, page))
