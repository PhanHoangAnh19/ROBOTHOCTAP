# Tầng schema: sự kiện và câu hỏi chỉ nhận văn bản, cấm mọi trường ngoài khai báo.
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

SessionIdType = Annotated[str, Field(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]

class EventSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AskPayload(EventSchema):
    question: str
    mode: str = "GIAI_TOAN"
    session_id: SessionIdType | None = None


class SensorEventPayload(EventSchema):
    event_type: str
    detail: str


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
