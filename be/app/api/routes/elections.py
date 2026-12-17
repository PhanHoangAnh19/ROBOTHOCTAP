# Tầng route: bầu chọn ban cán sự lớp. Giáo viên quản lý; admin chỉ xem; phụ huynh bỏ phiếu thay con.
from typing import Annotated, Literal

from fastapi import APIRouter, Depends

from app.api.dependencies import Connection, require_roles
from app.common.response import response
from app.schemas.elections import ElectionPayload, ElectionResponse, PositionPayload, VotePayload
from app.schemas.family import StatusResponse
from app.services import election_service as service

router = APIRouter(tags=["elections"])

Parent = Annotated[dict, Depends(require_roles("phu_huynh"))]
Staff = Annotated[dict, Depends(require_roles("admin", "giao_vien"))]
Teacher = Annotated[dict, Depends(require_roles("giao_vien"))]


@router.get("/classes/{class_id}/elections", response_model=list[ElectionResponse])
def class_elections(class_id: int, connection: Connection, session: Staff):
    return response(service.class_elections(connection, session, class_id))


@router.post("/classes/{class_id}/elections", response_model=ElectionResponse)
def create_election(class_id: int, payload: ElectionPayload, connection: Connection, session: Teacher):
    return response(service.create_election(connection, session, class_id, payload.model_dump()))


@router.post("/elections/{election_id}/positions", response_model=ElectionResponse)
def add_position(election_id: int, payload: PositionPayload, connection: Connection, session: Teacher):
    return response(service.add_position(connection, session, election_id, payload.name))


@router.delete("/elections/{election_id}/positions/{position_id}", response_model=ElectionResponse)
def delete_position(election_id: int, position_id: int, connection: Connection, session: Teacher):
    return response(service.delete_position(connection, session, election_id, position_id))


@router.post("/elections/{election_id}/{action}", response_model=ElectionResponse)
def set_status(election_id: int, action: Literal["close", "reopen"], connection: Connection, session: Teacher):
    return response(service.set_status(connection, session, election_id, "closed" if action == "close" else "open"))


@router.delete("/elections/{election_id}", response_model=StatusResponse)
def delete_election(election_id: int, connection: Connection, session: Teacher):
    return response(service.delete_election(connection, session, election_id))


@router.get("/students/{student_id}/elections", response_model=list[ElectionResponse])
def student_elections(student_id: int, connection: Connection, session: Parent):
    return response(service.student_elections(connection, session, student_id))


@router.put("/students/{student_id}/elections/{election_id}/votes", response_model=ElectionResponse)
def vote(student_id: int, election_id: int, payload: VotePayload, connection: Connection, session: Parent):
    return response(service.vote(connection, session, student_id, election_id, payload.position_id,
                                 payload.candidate_id))
