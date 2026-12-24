# Tầng schema: lời nhắn thuần văn bản và chỉ số báo cáo tổng hợp.
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool

from app.schemas.guards import TextNoImage


def validate_bridge_text(value: str) -> str:
    normalized = value.lower()
    if any(marker in normalized for marker in ("data:audio", "data:video", "data:application/octet-stream")):
        raise ValueError("Trường văn bản không được chứa dữ liệu âm thanh, video hoặc tệp nhị phân")
    if "\x00" in value:
        raise ValueError("Trường văn bản không được chứa ký tự NUL")
    return value


BridgeText = Annotated[TextNoImage, AfterValidator(validate_bridge_text)]
SenderLabel = Annotated[BridgeText, Field(max_length=40)]
MessageContent = Annotated[BridgeText, Field(min_length=1, max_length=240)]
ShortLabels = Annotated[list[Annotated[BridgeText, Field(min_length=1, max_length=48)]], Field(max_length=12)]
MAX_COUNT = 2_147_483_647  # PostgreSQL INTEGER
Count = Annotated[int, Field(strict=True, ge=0, le=MAX_COUNT)]


class BridgeSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MessagePayload(BridgeSchema):
    sender_label: SenderLabel = "Ba mẹ"
    content: MessageContent


class BridgeId(BridgeSchema):
    id: str


class PendingMessage(BridgeId, MessagePayload):
    created_at: datetime


class CreatedMessage(PendingMessage):
    status: Literal["PENDING"]


class PendingMessages(BridgeSchema):
    items: list[PendingMessage]


class AckPayload(BridgeSchema):
    pass


class AckResponse(BridgeId):
    status: Literal["ok"]
    delivered_at: datetime


class ReportFields(BridgeSchema):
    session_id: Annotated[BridgeText, Field(max_length=64)] | None = None
    report_type: Literal["PERIODIC", "HEALTH_ALERT", "SESSION_END"] = "PERIODIC"
    duration_minutes: Count = 0
    posture_alerts: Count = 0
    drowsy_alerts: Count = 0
    distracted_alerts: Count = 0
    water_breaks: Count = 0
    eye_breaks: Count = 0
    study_turns: Count = 0
    pages_read: Count = 0
    subjects_studied: ShortLabels = Field(default_factory=list)
    health_flags: ShortLabels = Field(default_factory=list)
    needs_parent_attention: StrictBool = False
    summary_text: Annotated[BridgeText, Field(max_length=500)]


class ReportPayload(ReportFields):
    duration_minutes: Annotated[float, Field(strict=True, ge=0, le=MAX_COUNT, allow_inf_nan=False)] = 0.0


class ReportResponse(BridgeId, ReportFields):
    created_at: datetime


class ParentReports(BridgeSchema):
    items: list[ReportResponse]
