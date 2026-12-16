# Tầng schema: bầu chọn ban cán sự lớp (chỉ chữ).
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.guards import TextNoImage

PositionName = Annotated[TextNoImage, Field(min_length=1, max_length=40, pattern=r"\S")]


class ElectionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[TextNoImage, Field(min_length=1, max_length=80, pattern=r"\S")] = "Bầu ban cán sự lớp"
    # Bỏ trống -> dùng chức danh mặc định (lớp trưởng, lớp phó học tập, lớp phó văn thể mỹ)
    positions: Annotated[list[PositionName], Field(max_length=15)] = []


class PositionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: PositionName


class VotePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    position_id: int
    candidate_id: int | None  # null = bỏ phiếu đã chọn


class Candidate(BaseModel):
    id: int
    nickname: str


class CandidateResult(Candidate):
    votes: int


class PositionResponse(BaseModel):
    id: int
    name: str
    results: list[CandidateResult] | None  # phụ huynh: None khi cuộc bầu chọn còn mở
    my_vote: int | None


class ElectionResponse(BaseModel):
    id: int
    class_id: int
    class_name: str
    title: str
    status: Literal["open", "closed"]
    created_at: datetime
    closed_at: datetime | None
    voter_count: int
    voted_count: int
    candidates: list[Candidate]
    positions: list[PositionResponse]
