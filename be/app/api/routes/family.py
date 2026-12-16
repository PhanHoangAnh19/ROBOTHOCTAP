# Tầng route: phụ huynh quản lý hồ sơ con / ghép robot / vào lớp; giáo viên quản lý lớp; xem hoạt động theo phạm vi.
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import Connection, require_roles
from app.common.response import response
from app.schemas.family import (
    ClassPayload, ClassResponse, FeedbackPayload, HomeworkPayload, HomeworkResponse, JoinPayload, PairPayload,
    StatusResponse, StudentEventsResponse, StudentHomework, StudentPayload, StudentResponse, StudentStatsResponse,
    SubmitPayload, OverviewResponse, StudentQuestion,
)
from app.services import family_service as service

students_router = APIRouter(prefix="/students", tags=["family"])
classes_router = APIRouter(prefix="/classes", tags=["family"])
events_router = APIRouter(tags=["family"])
homework_router = APIRouter(prefix="/homework", tags=["family"])

Anyone = Annotated[dict, Depends(require_roles("admin", "giao_vien", "phu_huynh"))]
Parent = Annotated[dict, Depends(require_roles("phu_huynh"))]
Staff = Annotated[dict, Depends(require_roles("admin", "giao_vien"))]  # xem
Teacher = Annotated[dict, Depends(require_roles("giao_vien"))]  # tạo / sửa / xóa (admin chỉ xem)
ParentOrTeacher = Annotated[dict, Depends(require_roles("giao_vien", "phu_huynh"))]


# ── Hồ sơ con ───────────────────────────────────────────────────────────────
@students_router.get("", response_model=list[StudentResponse])
def list_students(connection: Connection, session: Anyone):
    return response(service.list_students(connection, session))


@students_router.post("", response_model=StudentResponse)
def create_student(payload: StudentPayload, connection: Connection, session: Parent):
    return response(service.create_student(connection, session, payload.model_dump()))


@students_router.put("/{student_id}", response_model=StudentResponse)
def update_student(student_id: int, payload: StudentPayload, connection: Connection, session: Parent):
    return response(service.update_student(connection, session, student_id, payload.model_dump()))


@students_router.delete("/{student_id}", response_model=StatusResponse)
def delete_student(student_id: int, connection: Connection, session: Parent):
    return response(service.delete_student(connection, session, student_id))


@students_router.post("/{student_id}/robot", response_model=StudentResponse)
def link_robot(student_id: int, payload: PairPayload, connection: Connection, session: Parent):
    return response(service.link_robot(connection, session, student_id, payload.pair_code))


@students_router.delete("/{student_id}/robot", response_model=StudentResponse)
def unlink_robot(student_id: int, connection: Connection, session: Parent):
    return response(service.unlink_robot(connection, session, student_id))


@students_router.post("/{student_id}/classes", response_model=StudentResponse)
def join_class(student_id: int, payload: JoinPayload, connection: Connection, session: Parent):
    return response(service.join_class(connection, session, student_id, payload.join_code))


@students_router.delete("/{student_id}/classes/{class_id}", response_model=StatusResponse)
def leave_class(student_id: int, class_id: int, connection: Connection, session: ParentOrTeacher):
    return response(service.leave_class(connection, session, student_id, class_id))


# ── Lớp học ────────────────────────────────────────────────────────────────
@classes_router.get("", response_model=list[ClassResponse])
def list_classes(connection: Connection, session: Staff):
    return response(service.list_classes(connection, session))


@classes_router.post("", response_model=ClassResponse)
def create_class(payload: ClassPayload, connection: Connection, session: Teacher):
    return response(service.create_class(connection, session, payload.model_dump()))


@classes_router.delete("/{class_id}", response_model=StatusResponse)
def delete_class(class_id: int, connection: Connection, session: Teacher):
    return response(service.delete_class(connection, session, class_id))


@classes_router.post("/{class_id}/code", response_model=ClassResponse)
def new_class_code(class_id: int, connection: Connection, session: Teacher):
    return response(service.new_class_code(connection, session, class_id))


@classes_router.get("/{class_id}/students", response_model=list[StudentResponse])
def class_students(class_id: int, connection: Connection, session: Staff):
    return response(service.class_students(connection, session, class_id))


@students_router.get("/{student_id}/homework", response_model=list[StudentHomework])
def student_homework(student_id: int, connection: Connection, session: Parent):
    return response(service.student_homework(connection, session, student_id))


@students_router.put("/{student_id}/homework/{homework_id}", response_model=StatusResponse)
def submit_homework(student_id: int, homework_id: int, payload: SubmitPayload, connection: Connection, session: Parent):
    """Phụ huynh nộp (hoặc nộp lại khi giáo viên chưa nhận xét) bài làm của con bằng chữ."""
    return response(service.submit_homework(connection, session, student_id, homework_id, payload.answer))


@students_router.delete("/{student_id}/homework/{homework_id}", response_model=StatusResponse)
def withdraw_homework(student_id: int, homework_id: int, connection: Connection, session: Parent):
    return response(service.withdraw_homework(connection, session, student_id, homework_id))


@students_router.get("/{student_id}/questions", response_model=list[StudentQuestion])
def student_questions(student_id: int, connection: Connection, session: Anyone, limit: int = Query(50, ge=1, le=200)):
    return response(service.student_questions(connection, session, student_id, limit))


@students_router.get("/{student_id}/stats", response_model=StudentStatsResponse)
def student_stats(student_id: int, connection: Connection, session: Anyone, days: int = Query(7, ge=1, le=31)):
    return response(service.student_stats(connection, session, student_id, days))


# ── Bài tập (giáo viên giao theo lớp; admin chỉ xem) ───────────────────────
@classes_router.get("/{class_id}/homework", response_model=list[HomeworkResponse])
def class_homework(class_id: int, connection: Connection, session: Staff):
    return response(service.class_homework(connection, session, class_id))


@classes_router.post("/{class_id}/homework", response_model=HomeworkResponse)
def create_homework(class_id: int, payload: HomeworkPayload, connection: Connection, session: Teacher):
    return response(service.create_homework(connection, session, class_id, payload.model_dump()))


@homework_router.get("", response_model=list[HomeworkResponse])
def list_homework(connection: Connection, session: Staff):
    return response(service.list_homework(connection, session))


@homework_router.put("/{homework_id}/submissions/{student_id}", response_model=HomeworkResponse)
def review_submission(homework_id: int, student_id: int, payload: FeedbackPayload, connection: Connection,
                      session: Teacher):
    return response(service.review_submission(connection, session, homework_id, student_id, payload.feedback))


@homework_router.delete("/{homework_id}", response_model=StatusResponse)
def delete_homework(homework_id: int, connection: Connection, session: Teacher):
    return response(service.delete_homework(connection, session, homework_id))


# ── Hoạt động của các bé trong phạm vi ─────────────────────────────────────
@events_router.get("/student-events", response_model=StudentEventsResponse)
def student_events(connection: Connection, session: Anyone,
                   student_id: int | None = None, limit: int = Query(50, ge=1, le=200)):
    return response(service.student_events(connection, session, student_id, limit))


# ── Tổng quan lớp (số liệu thật cho dashboard giáo viên) ───────────────────
@events_router.get("/overview", response_model=OverviewResponse)
def class_overview(connection: Connection, session: Staff,
                   class_id: int | None = None, days: int = Query(7, ge=1, le=31)):
    return response(service.overview(connection, session, class_id, days))
