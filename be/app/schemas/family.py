# Tầng schema: hồ sơ con chỉ có biệt danh + lớp (không tên thật, không ảnh), lớp học và mã ghép.
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.guards import TextNoImage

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


class HomeworkPayload(FamilySchema):
    title: str = Field(min_length=1, max_length=80, pattern=r"\S")
    description: Annotated[TextNoImage, Field(max_length=1000)] = ""
    # Link tài liệu (vd Google Drive, trang sách giáo khoa điện tử) thay cho ảnh đề bài.
    resource_url: Annotated[str, Field(max_length=300, pattern=r"^https?://\S+$")] | None = None
    due_date: date | None = None


class SubmitPayload(FamilySchema):
    """Bài làm của con, gõ bằng chữ (không nhận ảnh)."""
    answer: Annotated[TextNoImage, Field(min_length=1, max_length=2000, pattern=r"\S")]


class FeedbackPayload(FamilySchema):
    feedback: Annotated[TextNoImage, Field(min_length=1, max_length=500, pattern=r"\S")]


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


class Submission(BaseModel):
    student_id: int
    nickname: str
    answer: str
    submitted_at: datetime
    feedback: str | None
    reviewed_at: datetime | None


class HomeworkResponse(BaseModel):
    id: int
    class_id: int
    class_name: str
    title: str
    description: str
    resource_url: str | None
    due_date: date | None
    created_at: datetime
    student_count: int
    submissions: list[Submission]


class StudentHomework(BaseModel):
    id: int
    class_id: int
    class_name: str
    title: str
    description: str
    resource_url: str | None
    due_date: date | None
    created_at: datetime
    status: Literal["todo", "submitted", "reviewed"]
    answer: str
    submitted_at: datetime | None
    feedback: str | None
    reviewed_at: datetime | None


class DayStats(BaseModel):
    day: date
    neck: int
    shoulder: int
    distance: int
    attention: int
    ai: int


class StatTotals(BaseModel):
    neck: int
    shoulder: int
    distance: int
    attention: int
    ai: int


class StudentStatsResponse(BaseModel):
    days: list[DayStats]
    totals: StatTotals


class OverviewStudent(StudentResponse):
    neck: int
    shoulder: int
    distance: int
    attention: int
    ai: int
    study_minutes: int
    homework_total: int
    homework_submitted: int
    last_event_at: datetime | None


class OverviewDay(BaseModel):
    day: date
    posture: int
    attention: int
    ai: int
    study_minutes: int


class TopQuestion(BaseModel):
    text: str
    count: int


class OverviewResponse(BaseModel):
    students: list[OverviewStudent]
    daily: list[OverviewDay]
    top_questions: list[TopQuestion]


class StudentQuestion(BaseModel):
    asked_at: datetime
    # robot: chụp trang vở / giọng nói (robot tự gọi AI); hoi_dap: hỏi bằng chữ qua backend
    source: Literal["robot", "hoi_dap"]
    mode: str
    question: str
    answer: str
    status: str
