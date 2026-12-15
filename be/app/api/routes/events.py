# Tầng route: giữ hai API ghi sự kiện và hỏi AI, không xử lý SQL hoặc ảnh.
# router: URL cũ không token; device_router: /api/v1 bắt buộc token robot và gắn sự kiện với bé đã ghép robot.
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import Connection, get_current_device
from app.common.response import response
from app.schemas.events import AskPayload, AskResponse, SensorEventPayload, SensorEventResponse
from app.services import event_service

router = APIRouter(tags=["events"])
device_router = APIRouter(tags=["events"])
Device = Annotated[dict, Depends(get_current_device)]


@router.post("/ask-ai", response_model=AskResponse)
def ask_ai(payload: AskPayload, connection: Connection):
    return response(event_service.ask(connection, **payload.model_dump()))


@router.post("/sensor-event", response_model=SensorEventResponse)
def sensor_event(payload: SensorEventPayload, connection: Connection):
    return response(event_service.receive(connection, **payload.model_dump()))


@device_router.post("/ask-ai", response_model=AskResponse)
def device_ask_ai(payload: AskPayload, connection: Connection, device: Device):
    return response(event_service.ask(connection, **payload.model_dump(), robot_id=device["id"]))


@device_router.post("/sensor-event", response_model=SensorEventResponse)
def device_sensor_event(payload: SensorEventPayload, connection: Connection, device: Device):
    return response(event_service.receive(connection, **payload.model_dump(), robot_id=device["id"]))
