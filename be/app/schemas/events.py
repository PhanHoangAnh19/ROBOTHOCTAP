# Tầng schema: sự kiện và câu hỏi chỉ nhận văn bản, cấm mọi trường ngoài khai báo.
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.guards import TextNoImage


class EventSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AskPayload(EventSchema):
    question: TextNoImage
    mode: str = "GIAI_TOAN"
    session_id: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")] | None = None


class SensorEventPayload(EventSchema):
    event_type: str
    detail: TextNoImage


class AskResponse(EventSchema):
    answer: str


class SensorEventResponse(EventSchema):
    status: str


class EventResponse(EventSchema):
    id: int
    timestamp: str
    event_type: str
    category_name: str
    detail: str
    duration_minutes: int
