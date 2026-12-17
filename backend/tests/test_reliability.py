from __future__ import annotations

import csv
import io
import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.db import Database
from backend.mqtt_service import MqttService
from backend.notifications import (
    NotificationDeliveryError,
    NotificationDispatcher,
    NotificationManager,
)
from backend.notify_channels._common import check_response
from backend.schemas import ScheduledSmsPatch, ScheduledSmsRequest
from backend.tests.helpers import ApiTestCase


class ReliabilityTests(ApiTestCase):
    def channel(self):
        return self.db.create_notification_channel(
            "durable",
            "feishu",
            True,
            {"url": "https://example.invalid"},
            events=["sms_received"],
        )

    def test_sms_and_delivery_rollback_together_then_recover(self):
        self.channel()
        payload = {"message_id": "atomic", "content": "must survive"}
        with patch.object(
            self.db,
            "enqueue_notification_deliveries",
            side_effect=sqlite3.OperationalError("busy"),
        ):
            with self.assertRaises(sqlite3.OperationalError):
                self.emit("air8000/dev-1/up/sms_received", payload)
        self.assertEqual(self.db.list_sms()[1], 0)
        self.emit("air8000/dev-1/up/sms_received", payload)
        self.emit("air8000/dev-1/up/sms_received", payload)
        self.assertEqual(self.db.list_sms()[1], 1)
        self.assertEqual(
            len(self.db._query("SELECT * FROM notification_deliveries")), 1
        )

    def test_notification_retry_restart_and_terminal_failure(self):
        self.channel()
        self.emit(
            "air8000/dev-1/up/sms_received", {"message_id": "retry", "content": "hi"}
        )
        manager = NotificationManager(self.db)
        dispatcher = NotificationDispatcher(manager)
        with patch.object(
            manager, "send_to_channel", side_effect=RuntimeError("HTTP 500")
        ):
            self.assertTrue(dispatcher.run_once())
        self.db._execute(
            "UPDATE notification_deliveries SET next_attempt_at='2000-01-01'"
        )
        recovered = NotificationDispatcher(manager)
        with patch.object(manager, "send_to_channel") as send:
            self.assertTrue(recovered.run_once())
            send.assert_called_once()
        row = self.db._query("SELECT * FROM notification_deliveries")[0]
        self.assertEqual((row["status"], row["attempts"]), ("sent", 2))
        self.emit(
            "air8000/dev-1/up/sms_received", {"message_id": "failure", "content": "hi"}
        )
        with patch.object(
            manager, "send_to_channel", side_effect=RuntimeError("business error")
        ):
            for _ in range(3):
                self.db._execute(
                    "UPDATE notification_deliveries SET next_attempt_at='2000-01-01'"
                )
                self.assertTrue(recovered.run_once())
        self.assertEqual(
            self.db._query("SELECT * FROM notification_deliveries ORDER BY id")[-1][
                "status"
            ],
            "failed",
        )
        self.emit(
            "air8000/dev-1/up/sms_received", {"message_id": "crash", "content": "hi"}
        )
        for attempt in range(1, 4):
            claimed = self.db.claim_notification_delivery()
            self.assertEqual(claimed["attempts"], attempt)
            self.db._execute(
                "UPDATE notification_deliveries SET claimed_at='2000-01-01' WHERE status='sending'"
            )
        self.assertIsNone(self.db.claim_notification_delivery())
        last = self.db._query("SELECT * FROM notification_deliveries ORDER BY id")[-1]
        self.assertEqual((last["status"], last["attempts"]), ("failed", 3))
        self.assertIn("unknown", last["last_error"])

    def test_all_json_channels_reject_http_200_business_failure(self):
        for channel in (
            "feishu",
            "dingding",
            "wecom",
            "telegram",
            "bark",
            "gotify",
            "vocechat",
        ):
            with (
                self.subTest(channel=channel),
                self.assertRaises(NotificationDeliveryError),
            ):
                check_response(
                    b'{"code":403,"errcode":403,"ok":false,"error":"denied"}', channel
                )
        for channel, data in (
            ("feishu", {"code": 0}),
            ("dingding", {"errcode": 0}),
            ("wecom", {"errcode": 0}),
            ("telegram", {"ok": True}),
            ("bark", {"code": 200}),
            ("gotify", {"id": 1}),
            ("vocechat", 123),
        ):
            check_response(json.dumps(data).encode(), channel)

    def test_large_device_pages_and_batched_formula_safe_csv(self):
        with self.db.transaction():
            for index in range(1205):
                self.db.upsert_device(
                    {
                        "device_id": f"bulk-{index:04}",
                        "device_model": "air8000",
                        "online": index % 2 == 0,
                    }
                )
                self.db.insert_sms(
                    {
                        "device_id": f"bulk-{index:04}",
                        "message_id": f"sms-{index}",
                        "sender": "+8610000",
                        "content": " =SUM(1,2)",
                        "direction": "inbound",
                    }
                )
        first, total = self.db.list_devices(
            page_size=200, status="online", lightweight=True
        )
        second, _ = self.db.list_devices(
            page_size=200, page=2, status="online", lightweight=True
        )
        self.assertEqual(total, 603)
        self.assertEqual(len(first), 200)
        self.assertFalse(
            {row["device_id"] for row in first} & {row["device_id"] for row in second}
        )
        self.assertNotIn("raw_json", first[0])
        self.assertTrue(all(row["is_online"] for row in first + second))
        batches = list(self.db.iter_records_csv("sms", {}))
        self.assertEqual(len(batches), 4)
        rows = list(csv.DictReader(io.StringIO("".join(batches))))
        self.assertEqual(len(rows), 1205)
        self.assertEqual(rows[0]["content"], "' =SUM(1,2)")
        self.assertEqual(rows[0]["sender"], "'+8610000")

    def test_command_timeout_can_be_resolved_by_late_terminal_receipt(self):
        self.db.touch_device("dev-1")
        self.db.create_command("dev-1", "late", "send_sms", {})
        self.db.mark_command_published("late", True, None)
        self.db._execute(
            "UPDATE commands SET created_at='2020-01-01T00:00:00+08:00' WHERE command_id='late'"
        )
        self.assertEqual(self.db.get_command("late")["status"], "unknown")
        self.emit(
            "air8000/dev-1/up/command_result", {"command_id": "late", "success": True}
        )
        self.emit(
            "air8000/dev-1/up/command_result",
            {"command_id": "late", "result_status": "unknown"},
        )
        self.assertEqual(self.db.get_command("late")["status"], "succeeded")

    def test_mqtt_defers_ack_until_commit_and_preserves_shutdown_message(self):
        order = []
        svc = MqttService(
            replace(self.settings, mqtt_enabled=True),
            Mock(side_effect=[sqlite3.OperationalError("busy"), None]),
        )
        client = SimpleNamespace(ack=lambda mid, qos: order.append((mid, qos)) or 0)
        message = SimpleNamespace(
            topic="air8000/dev-1/up/sms_received",
            payload=b'{"message_id":"m"}',
            mid=7,
            qos=1,
        )
        with patch.object(svc._stop, "wait", return_value=False):
            svc._on_message(client, None, message)
        self.assertEqual(svc.on_message.call_count, 2)
        self.assertEqual(order, [(7, 1)])
        svc._stop.set()
        svc._on_message(client, None, message)
        self.assertEqual(order, [(7, 1)])
        svc._stop.clear()
        message.payload = b"invalid json"
        svc._on_message(client, None, message)
        self.assertEqual(svc.invalid_messages, 1)
        self.assertEqual(len(order), 2)
        built = svc._build_client()
        self.assertFalse(built._clean_session)
        self.assertTrue(built._manual_ack)

    def test_subscription_rejection_and_device_identity_conflict(self):
        svc = MqttService(self.settings, Mock())
        svc._subscriptions.add(8)
        svc._on_subscribe(None, None, 8, [128])
        self.assertFalse(svc.subscribed)
        self.assertIn("rejected", svc.last_error)
        self.emit("air8000/shared/up/status", {"network": "wifi"})
        with self.assertRaises(ValueError):
            self.emit("air724ug/shared/up/sms_received", {"content": "conflict"})
        self.assertEqual(self.db.get_device_model("shared"), "air8000")
        self.assertEqual(self.db.list_sms()[1], 0)

    def test_v6_upgrade_has_consistent_backup_and_can_restore(self):
        path = Path(self.tmp.name) / "v6.db"
        schema = (Path(__file__).parent / "fixtures/schema_v6.sql").read_text(
            encoding="utf-8"
        )
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript(schema)
            conn.execute(
                "INSERT INTO sms_messages(device_id,direction,content,created_at) VALUES ('old','inbound','preserved','2026-01-01')"
            )
        db = Database(path)
        db.init()
        self.assertEqual(db.list_sms()[0][0]["content"], "preserved")
        backups = list(path.parent.glob("v6.before-v7-*.db"))
        self.assertEqual(len(backups), 1)
        restored = path.parent / "restored.db"
        with (
            closing(sqlite3.connect(backups[0])) as source,
            closing(sqlite3.connect(restored)) as target,
        ):
            self.assertEqual(source.execute("PRAGMA user_version").fetchone()[0], 6)
            source.backup(target)
        Database(restored).init()
        self.assertEqual(Database(restored).list_sms()[1], 1)

    def test_sync_versions_and_execution_progress_do_not_roll_back(self):
        self.emit(
            "air8000/dev-1/up/status",
            {"schedule_sync_protocol": 1, "schedule_sync_version": 0, "sim_identity_protocol": 1,
             "schedule_result_protocol": 2, "sim_id": 0, "iccid": "card-0"},
        )
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="stable",
                device_id="dev-1",
                receiver="10001",
                content="hello",
                execution_mode="device",
            ),
        )
        first = self.mqtt.published[-1][1]
        self.call(
            "PATCH",
            "/api/scheduled-sms/{task_id}",
            task_id=task["id"],
            req=ScheduledSmsPatch(content="updated"),
        )
        second = self.mqtt.published[-1][1]
        self.emit(
            "air8000/dev-1/up/command_result",
            {
                "command_id": first["command_id"],
                "success": True,
                "sync_version": first["args"]["sync_version"],
            },
        )
        self.assertTrue(self.db.device_schedule_sync_pending("dev-1"))
        self.emit(
            "air8000/dev-1/up/command_result",
            {
                "command_id": second["command_id"],
                "success": True,
                "sync_version": second["args"]["sync_version"],
            },
        )
        self.assertFalse(self.db.device_schedule_sync_pending("dev-1"))
        run = {
            "schedule_task_uuid": task["uuid"],
            "execution_id": "run-2",
            "iccid": "card-0",
            "scheduled_ts": 1800000000,
            "next_run_ts": 1800000300,
            "revision": 2,
            "success": True,
            "source": "manager",
        }
        self.emit("air8000/dev-1/up/scheduled_sms_result", run)
        next_run = self.db.get_scheduled_sms_task(task["id"])["next_run_at"]
        self.emit(
            "air8000/dev-1/up/scheduled_sms_result",
            {
                **run,
                "execution_id": "run-1",
                "scheduled_ts": 1799999000,
                "next_run_ts": 1799999300,
            },
        )
        self.assertEqual(
            self.db.get_scheduled_sms_task(task["id"])["next_run_at"], next_run
        )
        self.call(
            "PATCH",
            "/api/scheduled-sms/{task_id}",
            task_id=task["id"],
            req=ScheduledSmsPatch(execution_mode="backend"),
        )
        self.assertIsNone(self.db.claim_scheduled_sms_task(task["id"]))
        removal = self.mqtt.published[-1][1]
        self.assertEqual(removal["args"]["tasks"], [])
        self.emit(
            "air8000/dev-1/up/command_result",
            {
                "command_id": removal["command_id"],
                "success": True,
                "sync_version": removal["args"]["sync_version"],
            },
        )
        self.assertIsNotNone(self.db.claim_scheduled_sms_task(task["id"]))

    def test_real_asgi_auth_validation_and_command_response(self):
        client = TestClient(self.app)
        self.assertEqual(client.get("/api/devices").status_code, 401)
        login = client.post(
            "/api/auth/login", json={"username": "admin", "password": "admin"}
        )
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": "Bearer " + login.json()["auth_token"]}
        self.assertEqual(
            client.post(
                "/api/devices/dev-1/commands", headers=headers, json={}
            ).status_code,
            422,
        )
        self.emit("air8000/dev-1/up/status", {})
        response = client.post(
            "/api/devices/dev-1/commands",
            headers=headers,
            json={"command": "report_status", "args": {}},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["command_id"])
        self.assertEqual(response.json()["status"], "published")
