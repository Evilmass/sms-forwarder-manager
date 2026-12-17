"""Notification channel CRUD and delivery test endpoints."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ..api_utils import json_object, model_dump
from ..auth import get_current_user
from ..db import Database, epoch_seconds
from ..device_service import ensure_device
from ..notifications import (
    NotificationConfigError,
    NotificationDeliveryError,
    NotificationManager,
    apply_notification_defaults,
    notification_default_fields,
    prepare_notification_config,
    present_notification_channel,
    validate_notification_channel_ready,
)
from ..schemas import NOTIFICATION_EVENTS, NotificationPatch, NotificationRequest

logger = logging.getLogger(__name__)


def _notification_events(events: list[str] | None) -> list[str]:
    normalized = sorted(
        {str(item).strip() for item in (events or []) if str(item).strip()}
    )
    invalid = sorted(set(normalized) - NOTIFICATION_EVENTS)
    if invalid:
        raise HTTPException(
            status_code=400,
            detail=f"unsupported notification events: {', '.join(invalid)}",
        )
    return normalized


_TARGET_HOST_FIELDS: dict[str, tuple[str, ...]] = {
    "vocechat": ("server_url", "server"),
    "bark": ("endpoint",),
    "smtp": ("host", "port"),
}
_TARGET_CREDENTIAL_FIELDS: dict[str, tuple[str, ...]] = {
    "vocechat": ("api_key",),
    "bark": ("key",),
    "smtp": ("password",),
}


def _host_changed(type_: str, before: dict[str, Any], incoming: dict[str, Any]) -> bool:
    for field in _TARGET_HOST_FIELDS.get(type_, ()):
        if field in incoming and incoming[field] not in (None, ""):
            if str(incoming[field]).strip() != str(before.get(field) or "").strip():
                return True
    return False


def _strip_inherited_secrets_if_host_changed(
    type_: str,
    before: dict[str, Any],
    incoming: dict[str, Any],
    merged: dict[str, Any],
) -> dict[str, Any]:
    """Prevent secret exfiltration by changing destination host while reusing old encrypted credentials."""
    if not _host_changed(type_, before, incoming):
        return merged
    cleaned = dict(merged)
    for secret_field in _TARGET_CREDENTIAL_FIELDS.get(type_, ()):
        if secret_field not in incoming or incoming[secret_field] in (None, ""):
            cleaned.pop(secret_field, None)
    return cleaned


def build_router(db: Database, notifier: NotificationManager) -> APIRouter:
    router = APIRouter(dependencies=[Depends(get_current_user)])

    @router.get("/api/notifications")
    def list_notifications() -> list[dict[str, Any]]:
        return [
            present_notification_channel(item)
            for item in db.list_notification_channels()
        ]

    @router.get("/api/notifications/global")
    def list_global_notifications() -> list[dict[str, Any]]:
        return [
            present_notification_channel(item)
            for item in db.list_global_notification_channels()
        ]

    @router.get("/api/notifications/defaults/{type_}")
    def get_notification_defaults(type_: str) -> dict[str, Any]:
        try:
            return {
                "type": type_.strip().lower(),
                "fields": notification_default_fields(type_),
            }
        except NotificationConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/notifications")
    def create_notification(
        req: NotificationRequest,
        copy_from: int | None = None,
    ) -> dict[str, Any]:
        type_ = req.type.strip().lower()
        config = dict(req.config)
        if req.device_id:
            ensure_device(db, req.device_id)
        if copy_from is not None:
            source = db.get_notification_channel(copy_from)
            if not source:
                raise HTTPException(status_code=404, detail="source channel not found")
            if str(source.get("type") or "").strip().lower() != type_:
                raise HTTPException(
                    status_code=400,
                    detail="source channel type does not match target channel type",
                )
            source_config = json_object(source.get("config_json"))
            merged_copy = {**source_config, **config}
            config = _strip_inherited_secrets_if_host_changed(
                type_, source_config, config, merged_copy
            )
        config = apply_notification_defaults(type_, config)
        events = _notification_events(req.events)
        try:
            stored = prepare_notification_config(type_, config, enabled=True)
            row = db.create_notification_channel(
                req.name.strip(),
                type_,
                req.enabled,
                stored,
                req.device_id,
                events=events,
            )
        except NotificationConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return present_notification_channel(row)

    @router.patch("/api/notifications/{channel_id}")
    def update_notification(channel_id: int, req: NotificationPatch) -> dict[str, Any]:
        current = db.get_notification_channel(channel_id)
        if not current:
            raise HTTPException(
                status_code=404, detail="notification channel not found"
            )
        patch = model_dump(req)
        if patch.get("device_id"):
            ensure_device(db, str(patch["device_id"]))
        type_ = str(patch.get("type") or current["type"]).strip().lower()
        type_changed = "type" in patch and type_ != str(current["type"]).strip().lower()
        if type_changed and "config" not in patch:
            raise HTTPException(
                status_code=400,
                detail="config is required when notification type changes",
            )
        enabled = bool(patch.get("enabled", current.get("enabled")))
        if "events" in patch:
            patch["events"] = _notification_events(patch["events"])
        current_config = json_object(current.get("config_json"))
        incoming_config = dict(patch.get("config") or {})
        merged = (
            incoming_config
            if type_changed
            else _strip_inherited_secrets_if_host_changed(
                type_,
                current_config,
                incoming_config,
                {**current_config, **incoming_config},
            )
        )
        if "config" in patch or "type" in patch or enabled:
            try:
                patch["config"] = prepare_notification_config(
                    type_, merged, enabled=enabled
                )
            except NotificationConfigError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        row = db.update_notification_channel(channel_id, patch)
        if not row:
            raise HTTPException(
                status_code=404, detail="notification channel not found"
            )
        return present_notification_channel(row)

    @router.delete("/api/notifications/{channel_id}")
    def delete_notification(channel_id: int) -> dict[str, bool]:
        if not db.delete_notification_channel(channel_id):
            raise HTTPException(
                status_code=404, detail="notification channel not found"
            )
        return {"ok": True}

    @router.post("/api/notifications/{channel_id}/test")
    def test_notification(channel_id: int) -> dict[str, Any]:
        channel = db.get_notification_channel(channel_id)
        if not channel:
            raise HTTPException(
                status_code=404, detail="notification channel not found"
            )
        try:
            validate_notification_channel_ready(
                str(channel["type"]), json_object(channel.get("config_json"))
            )
            notifier.send_to_channel(
                channel,
                "test",
                {
                    "event": "test",
                    "device_id": "system",
                    "ts": epoch_seconds(),
                    "message": "SMS Cluster Manager notification test.",
                },
            )
        except NotificationConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except NotificationDeliveryError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("notification test failed for channel_id=%s", channel_id)
            raise HTTPException(
                status_code=502, detail="notification delivery failed"
            ) from exc
        return {"ok": True, "channel_id": channel_id}

    return router
