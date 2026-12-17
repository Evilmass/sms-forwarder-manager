from __future__ import annotations

import json

from fastapi import HTTPException

from backend.main import BatchCommandRequest, CommandRequest
from backend.tests.helpers import ApiTestCase


class CommandTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.emit(
            "air8000/dev-1/up/status",
            {"event": "status", "device_id": "dev-1", "ts": 1779288000},
        )

    def test_command_token_is_wire_only(self) -> None:
        body = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(
                command="send_sms", args={"receiver": "+100", "content": "hello"}
            ),
        )

        self.assertTrue(body["published"])
        wire_payload = self.mqtt.published[0][1]
        self.assertEqual(wire_payload["auth"]["token"], "test-token")
        stored = self.db.get_command(body["command_id"])
        self.assertNotIn("auth", json.loads(stored["payload_json"]))
        self.assertNotIn("test-token", json.dumps(stored, ensure_ascii=False))
        self.assertNotIn("auth", body["payload"])

    def test_command_token_value_is_redacted_from_arbitrary_fields_and_errors(
        self,
    ) -> None:
        body = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(
                command="test_notify",
                args={"note": "prefix test-token suffix"},
            ),
        )
        stored = self.db.get_command(body["command_id"])
        self.assertNotIn("test-token", json.dumps(stored, ensure_ascii=False))
        self.assertNotIn("test-token", json.dumps(body, ensure_ascii=False))
        self.assertEqual(
            self.mqtt.published[-1][1]["args"]["note"],
            "prefix test-token suffix",
        )

        self.mqtt.publish_command = lambda *_args, **_kwargs: (
            False,
            "publish failed with test-token",
        )
        failed = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(command="device_info"),
        )
        self.assertNotIn("test-token", json.dumps(failed, ensure_ascii=False))
        self.assertNotIn(
            "test-token",
            json.dumps(self.db.get_command(failed["command_id"]), ensure_ascii=False),
        )

    def test_command_result_updates_exact_command(self) -> None:
        first = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(command="device_info"),
        )
        second = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(
                command="set_poll_interval", args={"interval_ms": 600000}
            ),
        )
        self.assertNotEqual(first["command_id"], second["command_id"])
        self.emit(
            "air8000/dev-1/up/command_result",
            {
                "event": "command_result",
                "device_id": "dev-1",
                "command_id": first["command_id"],
                "success": True,
                "ts": 1779288002,
            },
        )
        self.assertEqual(
            self.db.get_command(first["command_id"])["status"], "succeeded"
        )
        self.assertEqual(
            self.db.get_command(second["command_id"])["status"], "published"
        )

    def test_fast_command_result_cannot_be_overwritten_by_publish_completion(
        self,
    ) -> None:
        def publish_with_immediate_result(device_id, payload, **_kwargs):
            self.emit(
                f"air8000/{device_id}/up/command_result",
                {
                    "event": "command_result",
                    "device_id": device_id,
                    "command_id": payload["command_id"],
                    "success": True,
                },
            )
            return True, None

        self.mqtt.publish_command = publish_with_immediate_result
        body = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(command="device_info"),
        )
        self.assertEqual(body["status"], "succeeded")
        self.assertEqual(self.db.get_command(body["command_id"])["status"], "succeeded")

    def test_command_result_cannot_cross_device_boundary(self) -> None:
        self.emit(
            "air8000/dev-2/up/status",
            {"event": "status", "device_id": "dev-2", "signal": 10},
        )
        body = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(command="device_info"),
        )
        self.emit(
            "air8000/dev-2/up/command_result",
            {
                "event": "command_result",
                "device_id": "dev-1",
                "command_id": body["command_id"],
                "success": True,
            },
        )
        self.assertEqual(self.db.get_command(body["command_id"])["status"], "published")

    def test_poll_interval_command_is_kept(self) -> None:
        poll = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(
                command="set_poll_interval", args={"interval_ms": 60000}
            ),
        )
        self.assertTrue(poll["published"])

    def test_removed_commands_are_rejected(self) -> None:
        for command in (
            "report_location",
            "ap-config-start",
            "ap_config_status",
            "set_log_interval",
        ):
            with self.assertRaises(HTTPException) as ctx:
                self.call(
                    "POST",
                    "/api/devices/{device_id}/commands",
                    device_id="dev-1",
                    req=CommandRequest(command=command),
                )
            self.assertEqual(ctx.exception.status_code, 400)
        with self.assertRaises(AssertionError):
            self.call(
                "POST",
                "/api/devices/{device_id}/commands/ap-config-stop",
                device_id="dev-1",
            )

    def test_test_notify_accepts_only_device_supported_channels(self) -> None:
        from backend.commands_service import DEVICE_NOTIFY_CHANNELS

        for channel in sorted(DEVICE_NOTIFY_CHANNELS):
            body = self.call(
                "POST",
                "/api/devices/{device_id}/commands",
                device_id="dev-1",
                req=CommandRequest(command="test_notify", args={"channel": channel}),
            )
            self.assertTrue(body["published"], channel)
        for channel in ("pushdeer", "pushover", "ntfy", "next_smtp_proxy", "http"):
            with self.assertRaises(HTTPException) as ctx:
                self.call(
                    "POST",
                    "/api/devices/{device_id}/commands",
                    device_id="dev-1",
                    req=CommandRequest(
                        command="test_notify", args={"channel": channel}
                    ),
                )
            self.assertEqual(ctx.exception.status_code, 400)

    def test_publish_failure_is_returned(self) -> None:
        self.mqtt._publish_fail = True
        body = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(command="device_info"),
        )
        self.assertFalse(body["published"])
        self.assertEqual(body["status"], "publish_failed")
        self.assertIsNotNone(body["publish_error"])

    def test_batch_command_publishes_to_each_device(self) -> None:
        self.emit(
            "air8000/dev-2/up/status",
            {"event": "status", "device_id": "dev-2", "ts": 1779288001},
        )
        body = self.call(
            "POST",
            "/api/commands/batch",
            req=BatchCommandRequest(
                device_ids=["dev-1", "dev-2", "dev-1"], command="device_info"
            ),
        )
        self.assertEqual(body["total"], 2)
        self.assertEqual(body["succeeded"], 2)
        self.assertEqual(body["failed"], 0)
        self.assertEqual(
            sorted(item["device_id"] for item in body["results"]),
            ["dev-1", "dev-2"],
        )
        for item in body["results"]:
            self.assertTrue(item["published"], item["device_id"])
            self.assertEqual(
                self.db.get_command(item["command_id"])["status"], "published"
            )
        self.assertEqual(len(self.mqtt.published), 2)

    def test_batch_command_reports_missing_device(self) -> None:
        body = self.call(
            "POST",
            "/api/commands/batch",
            req=BatchCommandRequest(
                device_ids=["dev-1", "ghost"], command="report_status"
            ),
        )
        self.assertEqual(body["total"], 2)
        self.assertEqual(body["succeeded"], 1)
        self.assertEqual(body["failed"], 1)
        by_id = {item["device_id"]: item for item in body["results"]}
        self.assertFalse(by_id["ghost"]["ok"])
        self.assertEqual(by_id["ghost"]["error"], "device not found")
        self.assertTrue(by_id["dev-1"]["ok"])

    def test_batch_command_rejects_unknown_command(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            self.call(
                "POST",
                "/api/commands/batch",
                req=BatchCommandRequest(device_ids=["dev-1"], command="query_balance"),
            )
        self.assertEqual(ctx.exception.status_code, 400)

    def test_reboot_command_is_published(self) -> None:
        body = self.call(
            "POST",
            "/api/devices/{device_id}/commands",
            device_id="dev-1",
            req=CommandRequest(command="reboot"),
        )
        self.assertTrue(body["published"])
        self.assertEqual(self.mqtt.published[-1][1]["command"], "reboot")
