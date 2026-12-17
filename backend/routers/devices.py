"""Device listing, dashboard summary and device maintenance endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ..api_utils import model_dump, page_response, pagination
from ..auth import get_current_user
from ..db import Database
from ..schemas import DevicePatch, SimCardPatch


def build_router(db: Database) -> APIRouter:
    router = APIRouter(dependencies=[Depends(get_current_user)])

    @router.get("/api/sim-cards")
    def list_sim_cards(device_id: str | None = None, page: int = 1, page_size: int = 20) -> dict[str, Any]:
        page, page_size = pagination(page, page_size)
        items, total = db.list_sim_cards(device_id, page, page_size)
        return page_response(items, total, page, page_size)

    @router.patch("/api/sim-cards/{iccid}")
    def update_sim_card(iccid: str, req: SimCardPatch) -> dict[str, Any]:
        card = db.update_sim_card(iccid, req.alias, req.phone_number)
        if not card:
            raise HTTPException(status_code=404, detail="SIM card not found")
        return card

    @router.get("/api/devices")
    def list_devices(
        page: int = 1,
        page_size: int = 20,
        status: str | None = None,
        lightweight: bool = False,
    ) -> dict[str, Any]:
        page, page_size = pagination(page, page_size)
        items, total = db.list_devices(
            page_size=page_size, page=page, status=status, lightweight=lightweight
        )
        return page_response(items, total, page, page_size)

    @router.patch("/api/devices/{device_id}")
    def update_device(device_id: str, req: DevicePatch) -> dict[str, Any]:
        updates = model_dump(req)
        if not updates:
            raise HTTPException(status_code=400, detail="no fields to update")
        device = db.update_device(device_id, updates)
        if not device:
            raise HTTPException(status_code=404, detail="device not found")
        return device

    @router.delete("/api/devices/{device_id}")
    def delete_device(device_id: str) -> dict[str, bool]:
        with db.transaction():
            device = db.get_device(device_id) or {}
            schedule = db._json_object(device.get("reboot_schedule_json"))
            if schedule.get("enabled") or schedule.get("sync_pending"):
                raise HTTPException(status_code=409, detail="请先关闭定时重启并等待设备确认，再删除设备")
            if not db.delete_device(device_id):
                raise HTTPException(status_code=404, detail="device not found")
        return {"ok": True}

    @router.get("/api/dashboard/summary")
    def dashboard_summary() -> dict[str, Any]:
        summary = db.dashboard_summary()
        stats = summary.get("stats", summary)
        return {
            "stats": {
                "devices": int(stats.get("devices", stats.get("device_count", 0)) or 0),
                "sms": int(stats.get("sms", stats.get("sms_count", 0)) or 0),
                "commands": int(
                    stats.get("commands", stats.get("command_count", 0)) or 0
                ),
            },
            "devices": summary.get("devices", []),
            "recent_sms": summary.get("recent_sms", []),
        }

    return router
