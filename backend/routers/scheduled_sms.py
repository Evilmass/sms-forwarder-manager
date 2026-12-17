"""Scheduled SMS CRUD, manual runs and device task synchronization."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ..api_utils import page_response, pagination
from ..auth import get_current_user
from ..commands_service import create_and_publish_command
from ..config import Settings
from ..db import Database
from ..device_service import ensure_device, mark_device_sync
from ..mqtt_service import MqttService
from ..scheduled_sms_service import (
    FailureHook,
    apply_single_sim_device_default,
    bind_scheduled_card,
    claim_scheduled_task,
    publish_scheduled_sms_task,
    scheduled_sms_command_args,
    scheduled_sms_data,
    scheduled_sms_patch,
    sync_device_scheduled_tasks,
)
from ..schemas import ScheduledSmsPatch, ScheduledSmsRequest, ScheduledSmsResolution


def build_router(
    db: Database,
    mqtt_service: MqttService,
    settings: Settings,
    on_failure: FailureHook | None = None,
) -> APIRouter:
    router = APIRouter(dependencies=[Depends(get_current_user)])

    @router.get("/api/scheduled-sms")
    def list_scheduled_sms(
        page: int = 1,
        page_size: int = 20,
        device_id: str | None = None,
        execution_mode: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        page, page_size = pagination(page, page_size)
        items, total = db.list_scheduled_sms_tasks(
            page_size=page_size,
            page=page,
            device_id=device_id,
            execution_mode=execution_mode,
            enabled=enabled,
        )
        return page_response(items, total, page, page_size)

    @router.post("/api/scheduled-sms")
    def create_scheduled_sms(req: ScheduledSmsRequest) -> dict[str, Any]:
        data = scheduled_sms_data(req)
        ensure_device(db, data["device_id"])
        apply_single_sim_device_default(db, data)
        bind_scheduled_card(db, data)
        task = db.create_scheduled_sms_task(data)
        if task.get("execution_mode") == "device":
            mark_device_sync(db, task["device_id"], True)
            sync_device_scheduled_tasks(db, mqtt_service, settings, task["device_id"])
        return task

    @router.patch("/api/scheduled-sms/{task_id}")
    def update_scheduled_sms(task_id: int, req: ScheduledSmsPatch) -> dict[str, Any]:
        with db.transaction():
            before = db.get_scheduled_sms_task(task_id)
            if not before:
                raise HTTPException(
                    status_code=404, detail="scheduled sms task not found"
                )
            patch = scheduled_sms_patch(req)
            if not patch:
                raise HTTPException(status_code=400, detail="no fields to update")
            if patch.get("device_id"):
                ensure_device(db, patch["device_id"])
            apply_single_sim_device_default(db, patch, before)
            bind_scheduled_card(db, patch, before)
            if before.get("claim_token") or (
                patch.get("execution_mode", before["execution_mode"])
                != before["execution_mode"]
                and before.get("last_status") in {"published", "processing", "unknown"}
            ):
                raise HTTPException(
                    status_code=409,
                    detail="task execution has not completed; mode change is deferred",
                )
            task = db.update_scheduled_sms_task(task_id, patch)
            if not task:
                raise HTTPException(
                    status_code=404, detail="scheduled sms task not found"
                )
        if (
            before.get("execution_mode") == "device"
            or task.get("execution_mode") == "device"
        ):
            for device_id in {before["device_id"], task["device_id"]}:
                mark_device_sync(db, device_id, True)
                sync_device_scheduled_tasks(db, mqtt_service, settings, device_id)
        return task

    @router.delete("/api/scheduled-sms/{task_id}")
    def delete_scheduled_sms(task_id: int) -> dict[str, bool]:
        task = db.get_scheduled_sms_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="scheduled sms task not found")
        deleted = db.delete_scheduled_sms_task(task_id)
        if task.get("execution_mode") == "device":
            mark_device_sync(db, task["device_id"], True)
            sync_device_scheduled_tasks(db, mqtt_service, settings, task["device_id"])
        return {"ok": bool(deleted)}

    @router.post("/api/scheduled-sms/{task_id}/run-now")
    def run_scheduled_sms_now(task_id: int) -> dict[str, Any]:
        current = db.get_scheduled_sms_task(task_id)
        if not current:
            raise HTTPException(status_code=404, detail="scheduled sms task not found")
        if current.get("paused_reason") or not current.get("expected_iccid") or current.get("handoff_device_id"):
            raise HTTPException(status_code=409, detail="task is paused or awaiting executor handoff")
        if current.get("execution_mode") == "device":
            command = create_and_publish_command(
                db,
                mqtt_service,
                settings,
                current["device_id"],
                "send_sms",
                {**scheduled_sms_command_args(current), "manual_run": True},
            )
            return {
                "ok": bool(command.get("published")),
                "command": command,
                "task": current,
            }
        task = claim_scheduled_task(db, task_id)
        if not task:
            raise HTTPException(
                status_code=409, detail="task is missing or already running"
            )
        command = publish_scheduled_sms_task(
            db, mqtt_service, settings, task, on_failure=on_failure
        )
        return {
            "ok": bool(command.get("published")),
            "command": command,
            "task": db.get_scheduled_sms_task(task_id) or task,
        }

    @router.post("/api/devices/{device_id}/scheduled-sms/sync")
    def sync_device_scheduled_sms(device_id: str) -> dict[str, Any]:
        ensure_device(db, device_id)
        mark_device_sync(db, device_id, True)
        return sync_device_scheduled_tasks(db, mqtt_service, settings, device_id)

    @router.post("/api/scheduled-sms/{task_id}/resolve")
    def resolve_scheduled_sms(task_id: int, req: ScheduledSmsResolution, current_user: str = Depends(get_current_user)) -> dict[str, Any]:
        task = db.get_scheduled_sms_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="scheduled sms task not found")
        if not task.get("paused_reason"):
            raise HTTPException(status_code=409, detail="task does not need manual resolution")
        try:
            resolved = db.resolve_scheduled_sms(task_id, req.outcome, f"{current_user}: {req.note}")
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if resolved.get("execution_mode") == "device":
            sync_device_scheduled_tasks(db, mqtt_service, settings, resolved["device_id"])
        return resolved

    return router
