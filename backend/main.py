"""FastAPI application wiring: settings, lifespan, MQTT ingest and routers."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from .api_utils import redact_runtime_secret
from .auth import LoginRateLimiter, _set_settings
from .config import Settings
from .db import Database
from .device_service import device_schedule_sync_pending, is_online_payload
from .mqtt_service import MqttService
from .notification_dedup import NotificationDedup
from .notifications import (
    NotificationDispatcher,
    NotificationManager,
    configure_notification_security,
)
from .routers import auth as auth_routes
from .routers import commands as command_routes
from .routers import data as data_routes
from .routers import devices as device_routes
from .routers import health as health_routes
from .routers import notifications as notification_routes
from .routers import scheduled_sms as scheduled_routes
from .routers import reboot_schedule as reboot_schedule_routes
from .routers import sms as sms_routes
from .runtime_logging import install_runtime_file_logging
from .reboot_schedule_service import apply_reboot_schedule_result, observe_reboot_schedule, sync_reboot_schedule
from .scheduled_sms_service import (
    apply_scheduled_sync_command_result,
    scheduled_failure_payload,
    scheduled_sms_worker,
    sync_device_scheduled_tasks,
)
from .schemas import (  # noqa: F401 - re-exported for API users and tests
    NOTIFICATION_EVENTS,
    BatchCommandRequest,
    CommandRequest,
    DevicePatch,
    LoginRequest,
    NotificationPatch,
    NotificationRequest,
    ScheduledSmsPatch,
    ScheduledSmsRequest,
)

logger = logging.getLogger(__name__)

APP_VERSION = "0.3.0"


def create_app(
    settings: Settings | None = None,
    db: Database | None = None,
    mqtt_service: MqttService | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_notification_security(
        settings.notification_encryption_key,
        settings.notification_defaults,
        allow_private_urls=settings.notify_allow_private_urls,
        log_sensitive_values=settings.log_sensitive_values,
    )
    _set_settings(settings)
    db = db or Database(settings.db_path)
    notifier = NotificationManager(db)
    notification_dispatcher = NotificationDispatcher(notifier)
    rate_limiter = LoginRateLimiter(settings)
    dedup = NotificationDedup()

    def should_notify(event: str, payload: dict[str, Any], recorded: Any) -> bool:
        if event not in NOTIFICATION_EVENTS or recorded is False:
            return False
        return event in {"sms_received", "sms_sent"} or dedup.accept(
            event, payload, remember=False
        )

    def scheduled_failure(task: dict[str, Any], error: str | None) -> None:
        notification_dispatcher.enqueue(
            "scheduled_sms_failed", scheduled_failure_payload(task, error)
        )

    def acknowledge_sms(event: str, payload: dict[str, Any]) -> None:
        if event != "sms_received" or payload.get("receipt_protocol") != 1:
            return
        device_id, message_id = str(payload.get("device_id") or ""), str(payload.get("message_id") or "")
        if not device_id or not message_id:
            return
        receipt = db.sms_receipt(device_id, message_id)
        if receipt is None:
            return
        # This runs only after commit. Publication failure is recovered by the
        # device's stable-ID replay, including after either side restarts.
        try:
            mqtt_service.publish_command(
                device_id,
                {"command": "sms_receipt", "command_id": f"sms-receipt:{message_id}",
                 "device_id": device_id, "args": receipt,
                 "auth": {"token": settings.command_token}},
                device_model=db.get_device_model(device_id),
            )
        except Exception:
            logger.exception("SMS receipt publication deferred")

    notification_dispatcher.after_delivery = acknowledge_sms

    def handle_mqtt(topic: str, incoming: dict[str, Any]) -> None:
        payload = dict(incoming)
        parts = topic.split("/")
        if len(parts) >= 2:
            reported_device = payload.get("device_id")
            if reported_device and str(reported_device) != parts[1]:
                logger.warning(
                    "MQTT payload device_id did not match topic; topic identity used"
                )
            payload["device_model"] = parts[0]
            payload["device_id"] = parts[1]
        payload = redact_runtime_secret(payload, settings.command_token)
        event = str(payload.get("event") or topic.rsplit("/", 1)[-1])
        payload["event"] = event
        device_id = str(payload.get("device_id") or "")
        if event == "device_log":
            # Compatibility with devices that have not yet upgraded. The old
            # periodic log payload is intentionally discarded and never
            # persisted or forwarded to notification channels.
            if device_id:
                db.touch_device(device_id)
            return

        # 设备上下线翻转检测：记录 status/boot 处理前的显式 online 状态，
        # 与处理结果对比，仅在真正翻转时触发 device_online/device_offline 通知。
        previous_online: int | None = None
        if device_id and event in {"status", "boot"}:
            previous = db.get_device(device_id)
            if previous:
                previous_online = int(bool(previous.get("online")))

        notified = []
        with db.transaction():
            recorded: Any = db.record_mqtt_payload(topic, payload)

            if previous_online is not None:
                current = db.get_device(device_id) or {}
                current_online = int(bool(current.get("online")))
                if previous_online != current_online:
                    transition_event = (
                        "device_online" if current_online else "device_offline"
                    )
                    transition_payload = {
                        "device_id": device_id,
                        "device_model": payload.get("device_model"),
                        "alias": current.get("alias"),
                        "online": bool(current_online),
                    }
                    # 与其它 MQTT 事件共用 120s 去重窗口，避免网络抖动反复推送
                    if dedup.accept(
                        transition_event, transition_payload, remember=False
                    ):
                        notification_dispatcher.enqueue(
                            transition_event, transition_payload
                        )
                        notified.append((transition_event, transition_payload))

            if should_notify(event, payload, recorded):
                notification_dispatcher.enqueue(event, payload)
                if event not in {"sms_received", "sms_sent"}:
                    notified.append((event, payload))

            if event == "sms_received":
                db.reconcile_sms_fallback(payload)

            if event == "command_result":
                apply_scheduled_sync_command_result(db, payload)
                apply_reboot_schedule_result(db, payload)
            if event in {"sms_sent", "scheduled_sms_result", "command_result"} and recorded is not False \
                and (payload.get("schedule_task_id") or payload.get("schedule_task_uuid")) \
                and db.result_status(payload) in {"failed", "unknown"}:
                notification_dispatcher.enqueue("scheduled_sms_failed", {**payload, "event": "scheduled_sms_failed"})

        acknowledge_sms(event, payload)

        for notification_event, notification_payload in notified:
            dedup.accept(notification_event, notification_payload)

        if event in {"boot", "status"} and is_online_payload(payload):
            observe_reboot_schedule(db, payload)
            try:
                sync_reboot_schedule(db, mqtt_service, settings, device_id)
            except Exception:
                logger.exception("reboot schedule sync deferred for %s", device_id)
            device = db.get_device(device_id) or {}
            if device.get("schedule_sync_version") and (
                event == "boot"
                or (
                    payload.get("schedule_sync_protocol")
                    and payload.get("schedule_sync_version")
                    != device.get("schedule_sync_version")
                )
            ):
                db.mark_device_schedule_sync_pending(device_id, True)
            if device_id and device_schedule_sync_pending(db, device_id):
                sync_device_scheduled_tasks(db, mqtt_service, settings, device_id)

    def record_dead_letter(topic: str, incoming: dict[str, Any], error: str) -> None:
        safe_payload = redact_runtime_secret(incoming, settings.command_token)
        safe_error = str(redact_runtime_secret(error, settings.command_token))
        db.record_mqtt_dead_letter(topic, safe_payload, safe_error)

    mqtt_service = mqtt_service or MqttService(
        settings, handle_mqtt, on_dead_letter=record_dead_letter
    )
    scheduler_stop = threading.Event()
    scheduler_thread: threading.Thread | None = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal scheduler_thread
        runtime_logging = install_runtime_file_logging(settings.log_dir)
        try:
            logger.info("backend starting; runtime_log_dir=%s", settings.log_dir)
            settings.validate_security()
            db.init()
            notification_dispatcher.start()
            mqtt_service.start()
            scheduler_stop.clear()
            scheduler_thread = threading.Thread(
                target=scheduled_sms_worker,
                args=(scheduler_stop, db, mqtt_service, settings, scheduled_failure),
                name="scheduled-sms-worker",
                daemon=True,
            )
            scheduler_thread.start()
            try:
                yield
            finally:
                scheduler_stop.set()
                mqtt_service.stop()
                notification_dispatcher.stop()
                if scheduler_thread:
                    scheduler_thread.join(timeout=2)
                logger.info("backend stopped")
        finally:
            runtime_logging.close()

    app = FastAPI(title="SMS Cluster Manager", version=APP_VERSION, lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.state.mqtt = mqtt_service
    app.state.handle_mqtt = handle_mqtt
    app.state.notification_dispatcher = notification_dispatcher

    app.include_router(health_routes.build_router(settings, db, mqtt_service))
    app.include_router(auth_routes.build_router(settings, db, rate_limiter))
    app.include_router(device_routes.build_router(db))
    app.include_router(reboot_schedule_routes.build_router(db, mqtt_service, settings))
    app.include_router(sms_routes.build_router(db))
    app.include_router(command_routes.build_router(db, mqtt_service, settings))
    app.include_router(
        scheduled_routes.build_router(
            db, mqtt_service, settings, on_failure=scheduled_failure
        )
    )
    app.include_router(notification_routes.build_router(db, notifier))
    app.include_router(data_routes.build_router(db))
    return app


app = create_app()
