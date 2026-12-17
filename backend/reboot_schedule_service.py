"""Persist and synchronize one device-owned reboot schedule per device."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from fastapi import HTTPException

from .commands_service import create_and_publish_command
from .config import Settings
from .db import ASIA_SHANGHAI, Database, now_shanghai
from .device_service import device_is_online
from .mqtt_service import MqttService
from .schemas import RebootScheduleRequest


def next_reboot_at(schedule: dict[str, Any], now: datetime | None = None) -> str | None:
    if not schedule.get("enabled"):
        return None
    now = (now or datetime.now(ASIA_SHANGHAI)).astimezone(ASIA_SHANGHAI)
    hour, minute = map(int, schedule["time"].split(":"))
    for offset in range(8):
        candidate = (now + timedelta(days=offset)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate > now and candidate.isoweekday() in schedule["weekdays"]:
            return candidate.isoformat()
    return None


def _load(db: Database, device_id: str) -> tuple[dict, dict]:
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="device not found")
    schedule = {"enabled": False, "time": "03:00", "weekdays": list(range(1, 8)),
                "version": 0, "ack_version": 0, "sync_pending": False,
                **db._json_object(device.get("reboot_schedule_json"))}
    return device, schedule


def _save(db: Database, device_id: str, schedule: dict) -> None:
    db._execute("UPDATE devices SET reboot_schedule_json=? WHERE device_id=?",
                (json.dumps(schedule, ensure_ascii=False), device_id))


def get_reboot_schedule(db: Database, device_id: str) -> dict:
    device, schedule = _load(db, device_id)
    raw = db._json_object(device.get("raw_json"))
    supported = raw.get("reboot_schedule_protocol") == 1
    state = "disabled" if not schedule["version"] else "synced"
    if schedule["version"] and not supported:
        state = "unsupported"
    elif schedule["sync_pending"]:
        state = "failed" if schedule.get("last_error") else "pending"
        command = db.get_command(schedule.get("sync_command_id")) if schedule.get("sync_command_id") else None
        if command and command["status"] == "unknown":
            state = "unknown"
    reported = db._json_object(raw.get("reboot_schedule"))
    return {**schedule, "supported": supported, "sync_state": state,
            "timezone": "Asia/Shanghai", "is_online": device_is_online(db, device_id),
            "next_run_at": next_reboot_at(schedule), "reported": reported}


def update_reboot_schedule(db: Database, device_id: str, req: RebootScheduleRequest) -> None:
    with db.transaction():
        _, previous = _load(db, device_id)
        if previous["version"] != req.version:
            raise HTTPException(status_code=409, detail="计划已被其他页面修改，请重新打开后编辑")
        values = {"enabled": req.enabled, "time": req.time, "weekdays": req.weekdays}
        if previous["version"] and all(previous[k] == v for k, v in values.items()):
            return
        _save(db, device_id, {**previous, **values, "version": previous["version"] + 1,
                             "sync_pending": True, "sync_command_id": None,
                             "last_error": None, "updated_at": now_shanghai()})


def sync_reboot_schedule(db: Database, mqtt: MqttService, settings: Settings, device_id: str, *, force: bool = False) -> None:
    device, schedule = _load(db, device_id)
    raw = db._json_object(device.get("raw_json"))
    if not schedule["version"] or raw.get("reboot_schedule_protocol") != 1:
        return
    reported = db._json_object(raw.get("reboot_schedule"))
    if not schedule["sync_pending"] and reported.get("version") == schedule["version"]:
        return
    if not device_is_online(db, device_id):
        return
    previous = db.get_command(schedule.get("sync_command_id")) if schedule.get("sync_command_id") else None
    if previous:
        age = (datetime.now(ASIA_SHANGHAI) - datetime.fromisoformat(previous["created_at"])).total_seconds()
        if age < 120 and (not force or previous["status"] in {"queued", "published", "processing"}):
            return

    def record_command(command_id: str) -> None:
        _, latest = _load(db, device_id)
        if (latest["version"], latest.get("sync_command_id")) != (schedule["version"], schedule.get("sync_command_id")):
            raise HTTPException(status_code=409, detail="计划同步状态已更新，请重试")
        _save(db, device_id, {**latest, "sync_pending": True, "sync_command_id": command_id, "last_error": None})

    row = create_and_publish_command(
        db, mqtt, settings, device_id, "reboot_schedule_sync",
        {key: schedule[key] for key in ("enabled", "time", "weekdays", "version")},
        before_publish=record_command,
    )
    if not row.get("published"):
        with db.transaction():
            _, latest = _load(db, device_id)
            if latest.get("sync_command_id") == row.get("command_id") and latest["sync_pending"]:
                _save(db, device_id, {**latest, "last_error": row.get("publish_error") or "MQTT publish failed"})


def apply_reboot_schedule_result(db: Database, payload: dict) -> None:
    command = db.get_command(str(payload.get("command_id") or ""))
    if not command or command["command"] != "reboot_schedule_sync" or command["device_id"] != payload.get("device_id"):
        return
    with db.transaction():
        _, schedule = _load(db, command["device_id"])
        version = json.loads(command["payload_json"])["args"]["version"]
        if (schedule.get("sync_command_id"), schedule["version"]) != (command["command_id"], version):
            return
        if payload.get("version") != version:
            return
        if payload.get("success") is True:
            _save(db, command["device_id"], {**schedule, "sync_pending": False, "ack_version": version, "last_error": None})
        elif schedule["sync_pending"]:
            _save(db, command["device_id"], {**schedule, "last_error": payload.get("error") or "device rejected schedule"})


def observe_reboot_schedule(db: Database, payload: dict) -> None:
    """A reboot/flash reset can invalidate an earlier acknowledgement."""
    with db.transaction():
        device, schedule = _load(db, payload["device_id"])
        raw = db._json_object(device.get("raw_json"))
        reported = db._json_object(raw.get("reboot_schedule"))
        if schedule["version"] and (raw.get("reboot_schedule_protocol") != 1 or reported.get("version") != schedule["version"]):
            _save(db, payload["device_id"], {**schedule, "sync_pending": True})
