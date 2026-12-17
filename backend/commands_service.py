"""Device command normalization and MQTT publishing."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import HTTPException

from .api_utils import json_object, redact_runtime_secret
from .config import Settings
from .db import Database, epoch_seconds
from .mqtt_service import MqttService
from .schemas import CommandRequest

COMMAND_ALIASES = {
    "send-sms": "send_sms",
    "switch-sim": "switch_sim",
    "device-info": "device_info",
    "report-status": "report_status",
    "set-poll-interval": "set_poll_interval",
    "test-notify": "test_notify",
}

ALLOWED_COMMANDS = {
    "send_sms",
    "switch_sim",
    "device_info",
    "report_status",
    "set_poll_interval",
    "test_notify",
    "reboot",
    "prioritize_sim",
}

# 设备端 util_notify_channels.lua 支持的兜底通知渠道（见设备端 config.NOTIFY.channels）。
# 管理端保留完整通知渠道，但下发 test_notify 时只放行设备端可执行的类型，避免必然失败的命令。
DEVICE_NOTIFY_CHANNELS = {
    "feishu",
    "dingding",
    "wecom",
    "telegram",
    "bark",
    "gotify",
    "vocechat",
    "smtp",
}


def normalize_command_request(req: CommandRequest) -> tuple[str, dict[str, Any]]:
    raw = req.command.strip()
    command = COMMAND_ALIASES.get(raw, raw.replace("-", "_"))
    if command not in ALLOWED_COMMANDS:
        raise HTTPException(status_code=400, detail=f"unsupported command: {raw}")
    args = dict(req.args or {})
    if (
        len(json.dumps(args, ensure_ascii=False, default=str).encode("utf-8"))
        > 16 * 1024
    ):
        raise HTTPException(status_code=400, detail="command arguments are too large")
    if command == "send_sms":
        if not str(args.get("receiver") or "").strip():
            raise HTTPException(status_code=400, detail="receiver is required")
        if not str(args.get("content") or "").strip():
            raise HTTPException(status_code=400, detail="content is required")
        if len(str(args["content"])) > 4096:
            raise HTTPException(status_code=400, detail="content is too large")
        if args.get("sim_id") not in (None, "", 0, 1, "0", "1"):
            raise HTTPException(status_code=400, detail="sim_id must be 0 or 1")
        if args.get("sim_id") not in (None, ""):
            args["sim_id"] = int(args["sim_id"])
    elif command == "switch_sim":
        if args.get("sim_id") not in (0, 1, "0", "1"):
            raise HTTPException(status_code=400, detail="sim_id must be 0 or 1")
        args["sim_id"] = int(args["sim_id"])
    elif command == "prioritize_sim":
        try:
            seconds = int(args.get("duration_seconds"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="duration_seconds is required") from exc
        if seconds != 0 and (seconds < 30 or seconds > 600 or args.get("sim_id") not in (0, 1, "0", "1")):
            raise HTTPException(status_code=400, detail="sim_id and duration_seconds (30..600) required")
        args["duration_seconds"] = seconds
        if seconds:
            args["sim_id"] = int(args["sim_id"])
    elif command == "set_poll_interval":
        try:
            interval = int(args.get("interval_ms"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="interval_ms is required"
            ) from exc
        if interval < 10_000:
            raise HTTPException(status_code=400, detail="interval_ms must be >= 10000")
        args["interval_ms"] = interval
    elif command == "test_notify":
        channel = str(args.get("channel") or "").strip().lower()
        if channel and channel not in DEVICE_NOTIFY_CHANNELS:
            raise HTTPException(
                status_code=400,
                detail=(
                    "unsupported device notify channel: "
                    f"{channel}; supported: {', '.join(sorted(DEVICE_NOTIFY_CHANNELS))}"
                ),
            )
        if channel:
            args["channel"] = channel
    return command, args


def create_and_publish_command(
    db: Database,
    mqtt_service: MqttService,
    settings: Settings,
    device_id: str,
    command: str,
    args: dict[str, Any],
    command_id: str | None = None,
    before_publish: Any = None,
) -> dict[str, Any]:
    if not device_id:
        raise HTTPException(status_code=400, detail="device_id is required")
    if command == "prioritize_sim":
        device = db.get_device(device_id) or {}
        if json_object(device.get("raw_json")).get("sim_priority_protocol") != 1:
            raise HTTPException(status_code=409, detail="device firmware does not support temporary SIM priority")
    if command == "send_sms" and args.get("expected_iccid"):
        device = db.get_device(device_id) or {}
        if json_object(device.get("raw_json")).get("sim_identity_protocol") != 1:
            raise HTTPException(status_code=409, detail="device firmware does not support SIM identity verification")
    command_id = command_id or str(uuid.uuid4())
    safe_args = redact_runtime_secret(args, settings.command_token)
    stored_payload = {
        "command_id": command_id,
        "command": command,
        "args": safe_args,
        "ts": epoch_seconds(),
    }
    with db.transaction():
        previous = db.get_command(command_id)
        if previous:
            # 上次进程可能已经发布，恢复时不能再次投递给不支持命令去重的旧设备。
            previous["published"] = previous["status"] != "publish_failed"
            previous["publish_error"] = previous.get("error")
            return previous
        db.create_command(device_id, command_id, command, stored_payload)
        if before_publish:
            before_publish(command_id)
    wire_payload = {
        **stored_payload,
        "args": args,
        "auth": {"token": settings.command_token},
    }
    published, error = mqtt_service.publish_command(
        device_id,
        wire_payload,
        device_model=db.get_device_model(device_id),
    )
    safe_error = redact_runtime_secret(error, settings.command_token)
    db.mark_command_published(command_id, published, safe_error)
    row = db.get_command(command_id) or {}
    row["payload"] = json_object(row.get("payload_json"))
    row["published"] = published
    row["publish_error"] = safe_error
    return row


def create_and_publish_command_batch(
    db: Database,
    mqtt_service: MqttService,
    settings: Settings,
    device_ids: list[str],
    command: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    """向多台设备发布同一条命令，逐台采集结果（设备不存在时跳过）。"""

    results: list[dict[str, Any]] = []
    for device_id in device_ids:
        if not db.get_device(device_id):
            results.append(
                {"device_id": device_id, "ok": False, "error": "device not found"}
            )
            continue
        try:
            row = create_and_publish_command(
                db, mqtt_service, settings, device_id, command, args
            )
        except HTTPException as exc:
            results.append(
                {
                    "device_id": device_id,
                    "ok": False,
                    "published": False,
                    "command_id": None,
                    "error": str(exc.detail),
                }
            )
            continue
        published = bool(row.get("published"))
        results.append(
            {
                "device_id": device_id,
                "ok": published,
                "published": published,
                "command_id": row.get("command_id"),
                "error": row.get("publish_error"),
            }
        )
    succeeded = sum(1 for item in results if item["ok"])
    return {
        "total": len(results),
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
        "results": results,
    }
