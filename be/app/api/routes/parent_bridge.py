# Tầng route: tài khoản gửi lời nhắn và đọc báo cáo, robot nhận lời nhắn và gửi báo cáo.
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.api.dependencies import Connection, get_current_device, require_roles
from app.common.response import response
from app.schemas.parent_bridge import (
    AckPayload, AckResponse, BridgeId, CreatedMessage, MessagePayload, ParentReports, PendingMessages, ReportPayload,
)
from app.services import parent_bridge_service as service


router = APIRouter(tags=["parent-bridge"])
Account = Annotated[dict, Depends(require_roles("admin", "giao_vien", "phu_huynh"))]
Device = Annotated[dict, Depends(get_current_device)]
ResourceId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]


@router.post("/devices/{device_id}/parent-messages", response_model=CreatedMessage)
def create_message(device_id: ResourceId, payload: MessagePayload, connection: Connection, session: Account):
    return response(service.create_message(connection, session, device_id, payload.model_dump()))


@router.get("/parent-messages/pending", response_model=PendingMessages)
def pending_messages(connection: Connection, device: Device):
    return response(service.pending_messages(connection, device["id"]))


@router.post("/parent-messages/{message_id}/ack", response_model=AckResponse)
def acknowledge_message(message_id: ResourceId, connection: Connection, device: Device, payload: AckPayload | None = None):
    return response(service.acknowledge_message(connection, device["id"], message_id))


@router.post("/parent-reports", response_model=BridgeId)
def create_report(payload: ReportPayload, connection: Connection, device: Device):
    return response(service.create_report(connection, device["id"], payload.model_dump()))


@router.get("/devices/{device_id}/parent-reports", response_model=ParentReports)
def latest_reports(device_id: ResourceId, connection: Connection, session: Account,
                   limit: Annotated[int, Query(ge=1, le=100)] = 20):
    return response(service.latest_reports(connection, session, device_id, limit))
