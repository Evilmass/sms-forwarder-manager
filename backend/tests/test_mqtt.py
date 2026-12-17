from __future__ import annotations

from dataclasses import replace

from backend.mqtt_service import MqttService
from backend.tests.helpers import ApiTestCase


class MqttTests(ApiTestCase):
    def test_mqtt_publish_uses_default_air8000_prefix(self) -> None:
        class PublishInfo:
            rc = 0

        class PublishClient:
            def __init__(self) -> None:
                self.topic = ""

            def publish(self, topic: str, payload: str, qos: int) -> PublishInfo:
                self.topic = topic
                return PublishInfo()

        svc = MqttService(
            replace(self.settings, mqtt_enabled=True), lambda _topic, _payload: None
        )
        client = PublishClient()
        svc.client = client
        ok, error = svc.publish_command("dev-x", {"command": "device_info"})
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual(client.topic, "air8000/dev-x/down/command")

    def test_mqtt_auth_failure_reports_offline_without_debounce(self) -> None:
        class SubscribeClient:
            def subscribe(self, topic: str, qos: int) -> tuple[int, int]:
                return 0, hash(topic)

        svc = MqttService(
            replace(self.settings, mqtt_enabled=True), lambda _topic, _payload: None
        )
        svc._on_connect(SubscribeClient(), None, None, 0)
        self.assertTrue(svc.status()["connected"])

        svc._on_disconnect(None, None, 5)
        status = svc.status()
        self.assertFalse(status["connected"])
        self.assertIn("rc=5", status["last_error"])

    def test_mqtt_transient_disconnect_keeps_debounce_window(self) -> None:
        class SubscribeClient:
            def subscribe(self, topic: str, qos: int) -> tuple[int, int]:
                return 0, hash(topic)

        svc = MqttService(
            replace(self.settings, mqtt_enabled=True), lambda _topic, _payload: None
        )
        svc._on_connect(SubscribeClient(), None, None, 0)
        svc._on_disconnect(None, None, 7)
        self.assertTrue(svc.status()["connected"])

    def test_runtime_mqtt_settings_route_is_removed(self) -> None:
        with self.assertRaises(AssertionError):
            self.call("GET", "/api/settings/mqtt")
