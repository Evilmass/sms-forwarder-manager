from __future__ import annotations

import inspect
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from backend.config import Settings
from backend.db import Database
from backend.main import create_app

TEST_NOTIFICATION_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


class FakeMqttService:
    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled
        self.started = False
        self.published: list[tuple[str, dict[str, Any]]] = []
        self._publish_fail = False
        self.last_device_model: str | None = None
        self.last_error: str | None = None

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.started = False

    def publish_command(
        self,
        device_id: str,
        payload: dict[str, Any],
        device_model: str | None = None,
    ) -> tuple[bool, str | None]:
        if self._publish_fail:
            return False, "simulated publish failure"
        self.last_device_model = device_model
        self.published.append((device_id, payload))
        return True, None

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "connected": self.enabled and self.started,
            "last_error": self.last_error,
        }


class ApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        settings = Settings(
            db_path=Path(self.tmp.name) / "test.db",
            mqtt_enabled=False,
            mqtt_host="127.0.0.1",
            mqtt_port=2883,
            mqtt_username="",
            mqtt_password="",
            mqtt_client_id="test",
            mqtt_tls=False,
            mqtt_qos=1,
            command_token="test-token",
            default_device_model="air8000",
            public_base_url="http://testserver",
            auth_enabled=True,
            auth_username="admin",
            auth_password="admin",
            jwt_secret="test-jwt-secret",
            allow_insecure_defaults=True,
            log_dir=Path(self.tmp.name) / "logs",
            notification_encryption_key=TEST_NOTIFICATION_KEY,
            notification_defaults={
                "NOTIFY_FEISHU_WEBHOOK_URL": "https://default.invalid/hook/abcd1234",
                "NOTIFY_GOTIFY_PRIORITY": "5",
                "TEST_NOTIFICATION_FEISHU_URL": "https://example.invalid",
                "TEST_NOTIFICATION_SMTP_PASSWORD": "smtp-password",
                "TEST_NOTIFICATION_TELEGRAM_TOKEN": "telegram-token",
                "TEST_NOTIFICATION_VOCECHAT_KEY": "vocechat-key",
                "TEST_NOTIFICATION_VOCECHAT_KEY_1": "vocechat-key-1",
                "TEST_NOTIFICATION_VOCECHAT_KEY_2": "vocechat-key-2",
            },
        )
        self.settings = settings
        self.db = Database(settings.db_path)
        self.db.init()
        self.mqtt = FakeMqttService()
        self.app = create_app(settings=settings, db=self.db, mqtt_service=self.mqtt)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @classmethod
    def _iter_routes(cls, routes: Any):
        for route in routes:
            nested = getattr(route, "routes", None)
            if nested:
                yield from cls._iter_routes(nested)
            original = getattr(route, "original_router", None)
            if original is not None and getattr(original, "routes", None):
                yield from cls._iter_routes(original.routes)
            yield route

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        for route in self._iter_routes(self.app.routes):
            if getattr(route, "path", None) == path and method in getattr(
                route, "methods", set()
            ):
                sig = inspect.signature(route.endpoint)
                if "current_user" in sig.parameters and "current_user" not in kwargs:
                    kwargs["current_user"] = "admin"
                result = route.endpoint(**kwargs)
                if getattr(result, "media_type", None) == "application/json":
                    return json.loads(result.body)
                return result
        raise AssertionError(f"Route not found: {method} {path}")

    def emit(self, topic: str, payload: dict[str, Any]) -> None:
        self.app.state.handle_mqtt(topic, payload)
