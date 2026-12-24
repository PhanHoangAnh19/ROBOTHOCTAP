# Tầng schema: log gọi LLM theo hợp đồng web-service/README.md; chỉ văn bản và số, cấm trường lạ.
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.guards import TextNoImage

Tokens = Annotated[int, Field(ge=0, le=10_000_000)]


class LlmLogPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Annotated[TextNoImage, Field(min_length=1, max_length=40)]
    question: Annotated[TextNoImage, Field(max_length=2000)]
    answer: Annotated[TextNoImage, Field(max_length=4000)]
    status: Literal["ok", "offline", "error"]
    provider: Annotated[TextNoImage, Field(max_length=60)] | None = None
    model: Annotated[TextNoImage, Field(max_length=80)] | None = None
    input_tokens: Tokens = 0
    output_tokens: Tokens = 0
    image_tokens: Tokens = 0
    latency_ms: int | None = Field(default=None, ge=0, le=600_000)
    cost_usd: float | None = Field(default=None, ge=0)
    session_id: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")] | None = None


class LlmLogAck(BaseModel):
    status: str


class LlmLogResponse(BaseModel):
    id: int
    timestamp: str
    mode: str
    question: str
    answer: str
    status: str
    provider: str | None
    model: str | None
    input_tokens: int
    output_tokens: int
    image_tokens: int
    latency_ms: int | None
    cost_usd: float | None


class LlmLogsResponse(BaseModel):
    logs: list[LlmLogResponse]
