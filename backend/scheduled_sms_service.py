"""Scheduled SMS tasks: request shaping, device sync and the background worker."""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable

from fastapi import HTTPException

from .api_utils import model_dump, time_filter
from .commands_service import create_and_publish_command
from .config import Settings
from .db import ASIA_SHANGHAI, Database, epoch_seconds, now_shanghai
from .device_service import device_is_online, mark_device_sync
from .mqtt_service import MqttService
from .schemas import ScheduledSmsPatch, ScheduledSmsRequest

logger = logging.getLogger(__name__)

FailureHook = Callable[[dict[str, Any], str | None], None]


def validate_execution_mode(mode: str | None) -> str:
    normalized = (mode or "backend").strip().lower()
    if normalized not in {"backend", "device"}:
        raise HTTPException(
            status_code=400, detail="execution_mode must be backend or device"
        )
    return normalized


def next_run_after_days(days: int, base: datetime | None = None) -> str:
    base = base or datetime.now(ASIA_SHANGHAI).replace(microsecond=0)
    return (base + timedelta(days=days)).isoformat()


def retry_run_at(base: datetime | None = None) -> str:
    base = base or datetime.now(ASIA_SHANGHAI).replace(microsecond=0)
    return (base + timedelta(hours=1)).isoformat()


def scheduled_sms_data(req: ScheduledSmsRequest) -> dict[str, Any]:
    data = model_dump(req)
    interval_days = int(data.get("interval_days") or 180)
    return {
        "name": str(data["name"]).strip(),
        "enabled": bool(data.get("enabled", True)),
        "device_id": str(data["device_id"]).strip(),
        "sim_id": int(data.get("sim_id", 0)),
        "receiver": str(data["receiver"]).strip(),
        "content": str(data["content"]),
        "interval_days": interval_days,
        "execution_mode": validate_execution_mode(data.get("execution_mode")),
        "next_run_at": time_filter(data.get("next_run_at"))
        or next_run_after_days(interval_days),
        "expected_iccid": req.expected_iccid,
        "grace_days": req.grace_days,
        "max_retries": req.max_retries,
        "retry_interval_minutes": req.retry_interval_minutes,
    }


def scheduled_sms_patch(req: ScheduledSmsPatch) -> dict[str, Any]:
    patch = model_dump(req)
    if any(value is None and key != "expected_iccid" for key, value in patch.items()):
        raise HTTPException(status_code=400, detail="task fields cannot be null")
    if "execution_mode" in patch:
        patch["execution_mode"] = validate_execution_mode(patch["execution_mode"])
    if "next_run_at" in patch and patch["next_run_at"] is not None:
        patch["next_run_at"] = time_filter(patch["next_run_at"])
    for key in ("name", "device_id", "receiver"):
        if key in patch and patch[key] is not None:
            patch[key] = str(patch[key]).strip()
    return patch


def apply_single_sim_device_default(
    db: Database, data: dict[str, Any], current: dict[str, Any] | None = None
) -> None:
    device_id = data.get("device_id") or (current or {}).get("device_id")
    if device_id and (db.get_device_model(str(device_id)) or "").lower() == "air724ug" and (
        not current or "device_id" in data or "sim_id" in data
    ):
        data["sim_id"] = 0


def bind_scheduled_card(db: Database, data: dict[str, Any], current: dict[str, Any] | None = None) -> None:
    """Binding/migration is a user edit; an observation never resumes a paused task."""
    merged = {**(current or {}), **data}
    if current and (current.get("paused_reason") in {"unknown", "awaiting_result"} or current.get("handoff_device_id")):
        raise HTTPException(status_code=409, detail="resolve the uncertain execution before editing this task")
    rebinding = not current or any(key in data for key in ("expected_iccid", "device_id", "sim_id", "next_run_at"))
    card = db.get_sim_card(str(merged.get("expected_iccid") or ""))
    if card is None and not merged.get("expected_iccid"):
        card = db._query_one("SELECT * FROM sim_cards WHERE device_id=? AND sim_id=? AND present=1 ORDER BY observed_at DESC LIMIT 1", (merged["device_id"], merged["sim_id"]))
    if not card:
        data["paused_reason"] = "identity_unverified"
        return
    data["expected_iccid"] = card["iccid"]
    if not card["present"] or card["device_id"] != merged["device_id"] or card["sim_id"] != merged["sim_id"]:
        raise HTTPException(status_code=409, detail="selected SIM has not been observed in the target device slot")
    device = db.get_device(merged["device_id"]) or {}
    raw = db._json_object(device.get("raw_json"))
    required = raw.get("sim_identity_protocol") == 1 and raw.get("schedule_result_protocol") == 2
    if not required:
        data["paused_reason"] = "firmware_upgrade_required"
    elif rebinding:
        data["paused_reason"] = None


def scheduled_sms_command_args(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "receiver": task["receiver"],
        "content": task["content"],
        "sim_id": int(task.get("sim_id", 0)),
        "schedule_task_id": task["id"],
        "schedule_task_uuid": task.get("uuid"),
        "schedule_name": task.get("name"),
        "expected_iccid": task.get("expected_iccid"),
        "revision": task.get("revision", 1),
        "attempt_no": int(task.get("retry_count") or 0) + 1,
        "deadline_ts": int(datetime.fromisoformat(task["deadline_at"]).timestamp()) if task.get("deadline_at") else None,
    }


def publish_scheduled_sms_task(
    db: Database,
    mqtt_service: MqttService,
    settings: Settings,
    task: dict[str, Any],
    on_failure: FailureHook | None = None,
) -> dict[str, Any]:
    if task.get("paused_reason") or not task.get("expected_iccid"):
        raise HTTPException(status_code=409, detail="task requires a verified SIM and resolved execution")
    raw = db._json_object((db.get_device(task["device_id"]) or {}).get("raw_json"))
    if raw.get("sim_identity_protocol") != 1 or raw.get("schedule_result_protocol") != 2:
        db._execute("UPDATE scheduled_sms_tasks SET paused_reason='firmware_upgrade_required',claim_token=NULL,claimed_at=NULL WHERE id=?", (task["id"],))
        return {"published": False, "publish_error": "device firmware requires upgrade", "command_id": None}
    card = db.get_sim_card(task["expected_iccid"])
    if not card or not card["present"] or (card["device_id"], card["sim_id"]) != (task["device_id"], task["sim_id"]):
        db._execute("UPDATE scheduled_sms_tasks SET paused_reason='card_changed',claim_token=NULL,claimed_at=NULL WHERE id=?", (task["id"],))
        return {"published": False, "publish_error": "SIM card changed", "command_id": None}
    if not device_is_online(db, task["device_id"]) or (task.get("deadline_at") and datetime.fromisoformat(task["deadline_at"]) < datetime.now(ASIA_SHANGHAI)):
        error = "device is offline" if not device_is_online(db, task["device_id"]) else "scheduled deadline exceeded"
        db.update_scheduled_sms_run(task["id"], None, "not_submitted", error, task["next_run_at"])
        if on_failure:
            on_failure(task, error)
        return {"published": False, "publish_error": error, "command_id": None}
    row = create_and_publish_command(
        db,
        mqtt_service,
        settings,
        task["device_id"],
        "send_sms",
        scheduled_sms_command_args(task),
        command_id=str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"sms:{task['uuid']}:{task.get('revision', 1)}:{task['next_run_at']}",
            )
        ),
        before_publish=lambda command_id: db.update_scheduled_sms_run(task["id"], command_id, "published", None, task["next_run_at"]),
    )
    published = bool(row.get("published"))
    db.update_scheduled_sms_run(
        int(task["id"]),
        row.get("command_id"),
        "published" if published else ("not_submitted" if row.get("publish_error") == "mqtt client is not running" else "unknown"),
        row.get("publish_error"),
        next_run_after_days(int(task.get("interval_days") or 180))
        if published
        else retry_run_at(),
    )
    if not published and on_failure:
        on_failure(task, row.get("publish_error"))
    return row


def initial_delay_ms(next_run_at: str | None) -> int:
    if not next_run_at:
        return 0
    try:
        dt = datetime.fromisoformat(str(next_run_at))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ASIA_SHANGHAI)
        return max(0, int((dt - datetime.now(ASIA_SHANGHAI)).total_seconds() * 1000))
    except ValueError:
        return 0


def device_schedule_payload(task: dict[str, Any]) -> dict[str, Any]:
    days = int(task.get("interval_days") or 180)
    return {
        "id": task["id"],
        "uuid": task.get("uuid"),
        "revision": task.get("revision", 1),
        "name": task.get("name"),
        "enabled": bool(task.get("enabled")),
        "sim_id": int(task.get("sim_id", 0)),
        "receiver": task["receiver"],
        "content": task["content"],
        "interval_ms": days * 24 * 60 * 60 * 1000,
        "interval_days": days,
        "next_run_at": task.get("next_run_at"),
        "next_run_ts": int(datetime.fromisoformat(task["next_run_at"]).timestamp()),
        "initial_delay_ms": initial_delay_ms(task.get("next_run_at")),
        "expected_iccid": task.get("expected_iccid"),
        "grace_days": task.get("grace_days", 3),
        "max_retries": task.get("max_retries", 3),
        "retry_interval_minutes": task.get("retry_interval_minutes", 60),
        "retry_count": task.get("retry_count", 0),
        "cycle_due_ts": int(datetime.fromisoformat(task.get("cycle_due_at") or task["next_run_at"]).timestamp()),
        "deadline_ts": int(datetime.fromisoformat(task["deadline_at"]).timestamp()) if task.get("deadline_at") else None,
        "last_success_ts": int(datetime.fromisoformat(task["last_success_at"]).timestamp()) if task.get("last_success_at") else None,
    }


def sync_device_scheduled_tasks(
    db: Database, mqtt_service: MqttService, settings: Settings, device_id: str
) -> dict[str, Any]:
    with db.transaction():
        tasks = db.list_device_scheduled_sms_tasks(device_id)
        device = db.get_device(device_id) or {}
        raw = db._json_object(device.get("raw_json"))
        if tasks and (raw.get("sim_identity_protocol") != 1 or raw.get("schedule_result_protocol") != 2):
            db._execute("UPDATE scheduled_sms_tasks SET paused_reason='firmware_upgrade_required',revision=revision+1 WHERE device_id=? AND execution_mode='device' AND paused_reason IS NULL", (device_id,))
            db.bump_device_schedule_version(device_id)
            device = db.get_device(device_id) or {}
            tasks = []
        if not device.get("schedule_sync_version"):
            db.bump_device_schedule_version(device_id)
            device = db.get_device(device_id) or {}
    version = device["schedule_sync_version"]
    previous = (
        db.get_command(device.get("schedule_sync_command_id"))
        if device.get("schedule_sync_command_id")
        else None
    )
    if previous and previous["status"] in {"queued", "published", "processing"}:
        previous_args = json.loads(previous["payload_json"]).get("args", {})
        age = (
            datetime.now(ASIA_SHANGHAI) - datetime.fromisoformat(previous["created_at"])
        ).total_seconds()
        if (
            previous_args.get("sync_version") == device.get("schedule_sync_version")
            and age < 120
        ):
            return {
                "ok": True,
                "command": previous,
                "task_count": len(tasks),
                "sync_pending": True,
            }
    if not device_is_online(db, device_id):
        mark_device_sync(db, device_id, True)
        return {
            "ok": False,
            "command": None,
            "task_count": len(tasks),
            "sync_pending": True,
            "publish_error": "device is offline",
        }

    def record_sync_command(command_id: str) -> None:
        changed = db._execute(
            "UPDATE devices SET schedule_sync_command_id=?,schedule_sync_pending=1 WHERE device_id=? AND schedule_sync_version=?",
            (command_id, device_id, version),
        )
        if not changed.rowcount:
            raise HTTPException(
                status_code=409, detail="schedule changed during sync; retry"
            )

    row = create_and_publish_command(
        db,
        mqtt_service,
        settings,
        device_id,
        "scheduled_sms_sync",
        {
            "tasks": [device_schedule_payload(task) for task in tasks],
            "sync_version": version,
        },
        before_publish=record_sync_command,
    )
    published = bool(row.get("published"))
    return {
        "ok": published,
        "command": row,
        "task_count": len(tasks),
        "sync_pending": db.device_schedule_sync_pending(device_id),
    }


def apply_scheduled_sync_command_result(db: Database, payload: dict[str, Any]) -> None:
    command_id = str(payload.get("command_id") or "")
    device_id = str(payload.get("device_id") or "")
    if not command_id or not device_id:
        return
    command = db.get_command(command_id)
    if (
        not command
        or command.get("command") != "scheduled_sms_sync"
        or str(command.get("device_id") or "") != device_id
    ):
        return
    args = json.loads(command["payload_json"]).get("args", {})
    version = args.get("sync_version", 0)
    device = db.get_device(device_id) or {}
    raw = json.loads(device.get("raw_json") or "{}")
    reported_version = payload.get("sync_version")
    # 旧固件不回传版本时，通过已保存的命令 ID 对应请求版本核对。
    if raw.get("schedule_sync_protocol") and reported_version != version:
        return
    if payload.get("success") is True:
        db.acknowledge_schedule_sync(device_id, version, command_id)


def claim_scheduled_task(db: Database, task_id: int) -> dict[str, Any] | None:
    return db.claim_scheduled_sms_task(task_id)


def run_scheduled_sms_once(
    db: Database,
    mqtt_service: MqttService,
    settings: Settings,
    on_failure: FailureHook | None = None,
) -> int:
    db.expire_commands()
    # Warn before the deadline and repeat daily until the activity is resolved.
    if on_failure:
        with db.transaction():
            warning_before = (datetime.now(ASIA_SHANGHAI) + timedelta(days=1)).isoformat()
            today = now_shanghai()[:10]
            for task in db._query("""SELECT * FROM scheduled_sms_tasks WHERE enabled=1 AND
                (deadline_at<=? OR (paused_reason IS NOT NULL AND paused_reason<>'awaiting_result'))
                AND (last_alert_at IS NULL OR substr(last_alert_at,1,10)<>?)""", (warning_before, today)):
                on_failure({**task, "execution_id": f"deadline:{task['uuid']}:{task.get('cycle_due_at')}:{today}"},
                           task.get("last_error") or task.get("paused_reason") or
                           ("keepalive activity is overdue" if task["deadline_at"] < now_shanghai() else "keepalive deadline is within 24 hours"))
                db._execute("UPDATE scheduled_sms_tasks SET last_alert_at=? WHERE id=?", (now_shanghai(), task["id"]))
    due = db.claim_due_scheduled_sms_tasks(now_shanghai(), limit=20)
    for task in due:
        try:
            publish_scheduled_sms_task(
                db, mqtt_service, settings, task, on_failure=on_failure
            )
        except Exception as exc:
            command_id = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"sms:{task['uuid']}:{task.get('revision', 1)}:{task['next_run_at']}",
                )
            )
            existing = db.get_command(command_id)
            uncertain = existing is not None
            db.update_scheduled_sms_run(
                int(task["id"]),
                command_id if uncertain else None,
                "unknown" if uncertain else "publish_failed",
                str(exc),
                next_run_after_days(int(task.get("interval_days") or 180))
                if uncertain
                else retry_run_at(),
            )
            if on_failure:
                on_failure(task, str(exc))
    return len(due)


def scheduled_sms_worker(
    stop_event: threading.Event,
    db: Database,
    mqtt_service: MqttService,
    settings: Settings,
    on_failure: FailureHook | None = None,
) -> None:
    loop_count = 0
    while not stop_event.wait(60):
        try:
            run_scheduled_sms_once(db, mqtt_service, settings, on_failure=on_failure)
            loop_count += 1
            if loop_count % 10 == 0:
                db.wal_checkpoint()
        except Exception:
            logger.exception("scheduled SMS worker iteration failed")


def scheduled_failure_payload(
    task: dict[str, Any], error: str | None
) -> dict[str, Any]:
    return {
        "event": "scheduled_sms_failed",
        "device_id": task.get("device_id"),
        "task_id": task.get("id"),
        "task_uuid": task.get("uuid"),
        "name": task.get("name"),
        "error": error or "publish failed",
        "ts": epoch_seconds(),
        "execution_id": task.get("execution_id"),
    }
