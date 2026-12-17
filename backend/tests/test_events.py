from __future__ import annotations

from backend.tests.helpers import ApiTestCase


class EventTests(ApiTestCase):
    def test_status_updates_are_field_level_and_sim_removed_is_explicit(self) -> None:
        self.emit(
            "air8000/dev-1/up/status",
            {
                "event": "status",
                "device_id": "dev-1",
                "imei": "1234567890",
                "iccid": "8986",
                "network": "wifi",
                "signal": 21,
                "version": "1.0.0",
                "ts": 1779288000,
            },
        )
        self.emit(
            "air8000/dev-1/up/firmware_version",
            {
                "event": "firmware_version",
                "device_id": "dev-1",
                "version": "1.1.0",
                "ts": 1779288060,
            },
        )
        device = self.db.get_device("dev-1")
        self.assertEqual(device["network"], "wifi")
        self.assertEqual(device["iccid"], "8986")
        self.assertEqual(device["version"], "1.1.0")

        self.emit(
            "air8000/dev-1/up/status",
            {
                "event": "status",
                "device_id": "dev-1",
                "iccid": "  ",
                "imsi": "",
                "network": "",
                "carrier_name": "",
                "online": False,
                "rssi": -91,
            },
        )
        device = self.db.get_device("dev-1")
        self.assertEqual(device["network"], "wifi")
        self.assertEqual(device["iccid"], "8986")
        self.assertEqual(device["rssi"], -91)
        self.assertEqual(device["online"], 0)

        self.emit(
            "air8000/dev-1/up/sim_removed",
            {"event": "sim_removed", "device_id": "dev-1", "ts": 1779288070},
        )
        self.assertIsNone(self.db.get_device("dev-1")["iccid"])

    def test_sms_is_idempotent(self) -> None:
        payload = {
            "event": "sms_received",
            "device_id": "dev-1",
            "message_id": "m-1",
            "direction": "inbound",
            "sender": "+100",
            "receiver": "+200",
            "content": "hello",
            "status": "received",
            "ts": 1779288001,
        }
        self.emit("air8000/dev-1/up/sms_received", payload)
        self.emit("air8000/dev-1/up/sms_received", dict(payload))
        messages = self.call("GET", "/api/sms")
        self.assertEqual(messages["total"], 1)
        self.assertEqual(messages["items"][0]["content"], "hello")

    def test_legacy_incoming_call_events_are_discarded(self) -> None:
        self.emit(
            "air8000/dev-1/up/incoming_call",
            {
                "event": "incoming_call",
                "device_id": "dev-1",
                "message_id": "call-1",
                "caller": "+8618900000000",
                "receiver": "+8613800000000",
                "sim_id": 0,
                "status": "ringing",
                "ts": 1779288200,
            },
        )
        self.assertEqual(self.call("GET", "/api/sms")["total"], 0)
        with self.assertRaises(AssertionError):
            self.call("GET", "/api/data/stats")
        self.assertNotIn("recent_calls", self.call("GET", "/api/dashboard/summary"))

    def test_legacy_device_logs_are_discarded_but_errors_remain_supported(self) -> None:
        self.emit(
            "air8000/dev-log/up/device_log",
            {
                "event": "device_log",
                "device_id": "dev-log",
                "log_content": "line one",
                "ts": 1779288300,
            },
        )
        self.emit(
            "air8000/dev-log/up/device_error",
            {
                "event": "device_error",
                "device_id": "dev-log",
                "log_content": "line two",
                "ts": 1779288301,
            },
        )
        self.assertIsNotNone(self.db.get_device("dev-log"))
        tables = {
            row["name"]
            for row in self.db._query(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        self.assertNotIn("device_events", tables)
        with self.assertRaises(AssertionError):
            self.call(
                "GET",
                "/api/devices/{device_id}/realtime-logs",
                device_id="dev-log",
                after=0,
            )

    def test_removed_debug_and_location_routes_are_absent(self) -> None:
        for method, path in (
            ("POST", "/api/events/ingest"),
            ("GET", "/api/locations"),
            ("GET", "/api/logs"),
            ("GET", "/api/settings/wifi"),
            ("GET", "/api/settings/mqtt"),
        ):
            with self.assertRaises(AssertionError):
                self.call(method, path)

    def test_device_offline_and_online_transitions_notify(self) -> None:
        self.db.create_notification_channel(
            "events",
            "feishu",
            True,
            {"url": "https://example.invalid"},
            events=["device_offline", "device_online"],
        )
        self.emit(
            "air8000/dev-live/up/status", {"event": "status", "device_id": "dev-live"}
        )
        self.db.update_device("dev-live", {"alias": "客厅设备"})
        self.assertEqual(self.db._query("SELECT * FROM notification_deliveries"), [])
        self.emit("air8000/dev-live/status", {"event": "status", "online": False})
        self.emit("air8000/dev-live/up/boot", {"event": "boot"})
        rows = self.db._query("SELECT * FROM notification_deliveries ORDER BY id")
        self.assertEqual(
            [row["event_type"] for row in rows], ["device_offline", "device_online"]
        )
        import json

        self.assertEqual(json.loads(rows[0]["payload_json"])["alias"], "客厅设备")

    def test_device_transition_notifications_are_deduplicated(self) -> None:
        self.db.create_notification_channel(
            "events",
            "feishu",
            True,
            {"url": "https://example.invalid"},
            events=["device_offline", "device_online"],
        )
        self.emit("air8000/dev-flap/up/status", {"event": "status"})
        self.emit("air8000/dev-flap/status", {"event": "status", "online": False})
        self.emit("air8000/dev-flap/up/boot", {"event": "boot"})
        self.emit("air8000/dev-flap/status", {"event": "status", "online": False})
        rows = self.db._query("SELECT * FROM notification_deliveries ORDER BY id")
        self.assertEqual(
            [row["event_type"] for row in rows], ["device_offline", "device_online"]
        )
        self.assertEqual(self.db.get_device("dev-flap")["online"], 0)
