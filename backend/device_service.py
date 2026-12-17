"""Device lookup helpers shared by the API routers."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from .db import Database


def device_exists(db: Database, device_id: str) -> bool:
    return bool(db.get_device(device_id))


def ensure_device(db: Database, device_id: str) -> None:
    if not device_exists(db, device_id):
        raise HTTPException(status_code=404, detail=f"device not found: {device_id}")


def device_is_online(db: Database, device_id: str) -> bool:
    device = db.get_device(device_id) or {}
    return bool(device.get("is_online"))


def is_online_payload(payload: dict[str, Any]) -> bool:
    if payload.get("online") is False:
        return False
    return str(payload.get("status") or "online").lower() != "offline"


def mark_device_sync(db: Database, device_id: str, pending: bool) -> None:
    db.mark_device_schedule_sync_pending(device_id, pending=pending)


def device_schedule_sync_pending(db: Database, device_id: str) -> bool:
    return bool(db.device_schedule_sync_pending(device_id))
