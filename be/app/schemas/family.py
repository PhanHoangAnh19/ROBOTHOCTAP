# Tầng schema: hồ sơ con chỉ có biệt danh + lớp (không tên thật, không ảnh), lớp học và mã ghép.
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Code = Annotated[str, Field(min_length=4, max_length=16, pattern=r"^[A-Za-z0-9 -]+$")]


class FamilySchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StudentPayload(FamilySchema):
    nickname: str = Field(min_length=1, max_length=30, pattern=r"\S")
    grade: int = Field(ge=1, le=5)


class PairPayload(FamilySchema):
    pair_code: Code


class JoinPayload(FamilySchema):
    join_code: Code


class ClassPayload(FamilySchema):
    name: str = Field(min_length=1, max_length=40, pattern=r"\S")


class ClassRef(BaseModel):
    id: int
    name: str


class RobotRef(BaseModel):
    id: int
    name: str


class StudentResponse(BaseModel):
    id: int
    nickname: str
    grade: int
    robot: RobotRef | None
    classes: list[ClassRef]
    created_at: datetime


class ClassResponse(BaseModel):
    id: int
    name: str
    join_code: str
    teacher_username: str
    student_count: int
    created_at: datetime


class StudentEvent(BaseModel):
    id: int
    timestamp: str
    event_type: str
    category_name: str
    detail: str
    duration_minutes: int
    student_id: int
    student_nickname: str


class StudentSummary(BaseModel):
    total_study_minutes: int
    posture_warnings: int
    attention_warnings: int
    ai_interactions: int


class StudentEventsResponse(BaseModel):
    summary: StudentSummary
    events: list[StudentEvent]


class StatusResponse(BaseModel):
    status: str
