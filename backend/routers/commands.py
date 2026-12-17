"""Command history and outbound command endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ..api_utils import page_response, pagination, time_filter
from ..auth import get_current_user
from ..commands_service import (
    create_and_publish_command,
    create_and_publish_command_batch,
    normalize_command_request,
)
from ..config import Settings
from ..db import Database
from ..device_service import ensure_device
from ..mqtt_service import MqttService
from ..schemas import BatchCommandRequest, CommandRequest


def build_router(
    db: Database, mqtt_service: MqttService, settings: Settings
) -> APIRouter:
    router = APIRouter(dependencies=[Depends(get_current_user)])

    @router.get("/api/commands")
    def list_commands(
        page: int = 1,
        page_size: int = 20,
        device_id: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        command_type: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        page, page_size = pagination(page, page_size)
        items, total = db.list_commands(
            page_size=page_size,
            page=page,
            device_id=device_id,
            start_time=time_filter(start_time),
            end_time=time_filter(end_time),
            command_type=command_type,
            status=status,
        )
        return page_response(items, total, page, page_size)

    @router.post("/api/devices/{device_id}/commands")
    def generic_device_command(device_id: str, req: CommandRequest) -> dict[str, Any]:
        ensure_device(db, device_id)
        command, args = normalize_command_request(req)
        return create_and_publish_command(
            db, mqtt_service, settings, device_id, command, args
        )

    @router.get("/api/commands/{command_id}")
    def command_result(command_id: str) -> dict[str, Any]:
        row = db.get_command(command_id)
        if not row:
            raise HTTPException(status_code=404, detail="command not found")
        return row

    @router.post("/api/commands/batch")
    def batch_device_command(req: BatchCommandRequest) -> dict[str, Any]:
        command, args = normalize_command_request(
            CommandRequest(command=req.command, args=req.args)
        )
        device_ids = list(
            dict.fromkeys(
                device_id.strip() for device_id in req.device_ids if device_id.strip()
            )
        )
        if not device_ids:
            raise HTTPException(status_code=400, detail="device_ids is required")
        return create_and_publish_command_batch(
            db, mqtt_service, settings, device_ids, command, args
        )

    return router
