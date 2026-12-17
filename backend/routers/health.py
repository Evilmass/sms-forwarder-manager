"""Health and service root endpoints (public)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from ..config import Settings
from ..db import Database
from ..mqtt_service import MqttService

API_VERSION = "0.3.0"


def build_router(
    settings: Settings, db: Database, mqtt_service: MqttService
) -> APIRouter:
    router = APIRouter()

    @router.get("/")
    def api_root() -> dict[str, Any]:
        return {
            "ok": True,
            "service": "SMS Cluster Manager API",
            "version": API_VERSION,
        }

    @router.get("/health")
    def health() -> Response:
        mqtt_status = mqtt_service.status()
        db_ok = db.ping()
        mqtt_ok = (not bool(mqtt_status.get("enabled", settings.mqtt_enabled))) or bool(
            mqtt_status.get("connected")
        )
        body = {
            "ok": db_ok and mqtt_ok,
            "mqtt": {
                "enabled": bool(mqtt_status.get("enabled", settings.mqtt_enabled)),
                "connected": bool(mqtt_status.get("connected")),
                "subscribed": bool(mqtt_status.get("subscribed", False)),
            },
            "database": {"ok": db_ok},
        }
        return JSONResponse(body, status_code=200 if body["ok"] else 503)

    return router
