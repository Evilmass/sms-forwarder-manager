import json
import sqlite3
from contextlib import closing
from datetime import datetime
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.db import ASIA_SHANGHAI, Database
from backend.reboot_schedule_service import next_reboot_at, sync_reboot_schedule
from backend.schemas import RebootScheduleRequest
from backend.tests.helpers import ApiTestCase


class RebootScheduleTests(ApiTestCase):
    path = "/api/devices/{device_id}/reboot-schedule"

    def setUp(self):
        super().setUp()
        self.observe()

    def observe(self, **extra):
        self.emit("air8000/dev-1/up/status", {"reboot_schedule_protocol": 1,
                  "reboot_schedule": {"version": 0, "enabled": False}, **extra})

    def get(self):
        return self.call("GET", self.path, device_id="dev-1")

    def save(self, **extra):
        return self.call("PUT", self.path, device_id="dev-1", req=RebootScheduleRequest(
            **{"enabled": True, "time": "03:00", "weekdays": [1, 3, 5], "version": 0, **extra}))

    def ack(self, command=None, **extra):
        command = command or self.mqtt.published[-1][1]
        self.emit("air8000/dev-1/up/command_result", {"command_id": command["command_id"],
                  "command": command["command"], "success": True, "version": command["args"]["version"], **extra})

    def test_save_waits_for_matching_device_ack_and_survives_restart(self):
        self.assertEqual(self.get()["sync_state"], "disabled")
        result = self.save()
        self.assertTrue(result["sync_pending"])
        wire = self.mqtt.published[-1][1]
        self.assertEqual(wire["command"], "reboot_schedule_sync")
        self.assertEqual(wire["auth"]["token"], self.settings.command_token)
        self.assertEqual(self.mqtt.last_device_model, "air8000")
        self.ack(version=99)
        self.assertTrue(self.get()["sync_pending"])
        self.ack(device_id="another")  # Topic identity is authoritative.
        self.assertEqual(self.get()["sync_state"], "synced")
        reopened = Database(self.settings.db_path)
        reopened.init()
        stored = json.loads(reopened.get_device("dev-1")["reboot_schedule_json"])
        self.assertEqual((stored["version"], stored["ack_version"], stored["time"]), (1, 1, "03:00"))
        self.assertFalse(stored["sync_pending"])

    def test_offline_save_and_disable_retry_on_status_without_immediate_reboot(self):
        self.observe(online=False)
        self.save()
        self.assertEqual(self.mqtt.published, [])
        self.observe()
        self.assertEqual(len(self.mqtt.published), 1)
        self.observe()
        self.assertEqual(len(self.mqtt.published), 1, "status flood resent in-flight sync")
        self.ack()
        disabled = self.save(version=1, enabled=False)
        self.assertIsNone(disabled["next_run_at"])
        self.assertTrue(disabled["sync_pending"])
        self.ack()
        self.assertEqual(self.get()["sync_state"], "synced")
        self.assertTrue(all(wire["command"] == "reboot_schedule_sync" for _, wire in self.mqtt.published))

    def test_old_version_cannot_ack_or_overwrite_new_editor(self):
        self.save()
        old = self.mqtt.published[-1][1]
        self.save(version=1, time="04:30")
        self.ack(old)
        self.assertTrue(self.get()["sync_pending"])
        with self.assertRaises(HTTPException) as raised:
            self.save(version=1, enabled=False)
        self.assertEqual(raised.exception.status_code, 409)
        self.ack()
        self.assertEqual(self.get()["ack_version"], 2)

    def test_publish_failure_and_device_rejection_remain_pending(self):
        self.mqtt._publish_fail = True
        self.assertEqual(self.save()["sync_state"], "failed")
        self.mqtt._publish_fail = False
        self.call("POST", self.path + "/sync", device_id="dev-1")
        self.ack(success=False, error="persistent storage unavailable")
        self.assertTrue(self.get()["sync_pending"])
        self.assertIn("storage", self.get()["last_error"])
        self.call("POST", self.path + "/sync", device_id="dev-1")
        self.ack()
        self.assertEqual(self.get()["sync_state"], "synced")

    def test_lost_receipt_retries_idempotent_config_and_boot_clears_old_capability(self):
        self.save()
        first = self.mqtt.published[-1][1]
        self.db._execute("UPDATE commands SET created_at='2000-01-01T00:00:00+08:00'")
        self.assertEqual(self.get()["sync_state"], "unknown")
        self.observe(reboot_schedule={"version": 1})
        second = self.mqtt.published[-1][1]
        self.assertNotEqual(first["command_id"], second["command_id"])
        self.assertEqual(first["args"], second["args"])
        self.ack()
        self.emit("air8000/dev-1/up/boot", {"online": True})
        self.assertFalse(self.get()["supported"])
        self.assertTrue(self.get()["sync_pending"])
        count = len(self.mqtt.published)
        sync_reboot_schedule(self.db, self.mqtt, self.settings, "dev-1", force=True)
        self.assertEqual(len(self.mqtt.published), count)

    def test_intent_is_committed_before_publish_and_write_failure_sends_nothing(self):
        original = self.mqtt.publish_command
        def publish(device_id, payload, **kwargs):
            stored = json.loads(Database(self.settings.db_path).get_device(device_id)["reboot_schedule_json"])
            self.assertEqual(stored["sync_command_id"], payload["command_id"])
            return original(device_id, payload, **kwargs)
        self.mqtt.publish_command = publish
        self.save()
        with patch("backend.reboot_schedule_service._save", side_effect=sqlite3.OperationalError("disk full")):
            with self.assertRaises(sqlite3.OperationalError):
                self.save(version=1, enabled=False)
        self.assertEqual(len(self.mqtt.published), 1)

    def test_validation_authentication_and_not_found(self):
        for values in ({"time": "24:00"}, {"time": "03:60"}, {"time": "3:00"},
                       {"weekdays": []}, {"weekdays": [0]}, {"weekdays": [1, 1]}, {"weekdays": [True]}, {"version": -1}):
            with self.assertRaises(ValidationError):
                RebootScheduleRequest(**{"enabled": True, "time": "03:00", "weekdays": [1], "version": 0, **values})
        with self.assertRaises(HTTPException) as raised:
            self.call("GET", self.path, device_id="missing")
        self.assertEqual(raised.exception.status_code, 404)
        with TestClient(self.app) as client:
            for method, suffix in (("get", ""), ("put", ""), ("post", "/sync")):
                response = getattr(client, method)("/api/devices/dev-1/reboot-schedule" + suffix)
                self.assertEqual(response.status_code, 401)

    def test_shanghai_daily_weekly_and_exact_boundary(self):
        schedule = {"enabled": True, "time": "03:00", "weekdays": [1]}
        now = datetime(2026, 9, 21, 2, 59, 59, tzinfo=ASIA_SHANGHAI)
        self.assertEqual(next_reboot_at(schedule, now), "2026-09-21T03:00:00+08:00")
        self.assertEqual(next_reboot_at(schedule, now.replace(hour=3, minute=0, second=0)), "2026-09-28T03:00:00+08:00")
        schedule["weekdays"] = list(range(1, 8))
        self.assertEqual(next_reboot_at(schedule, now.replace(hour=4)), "2026-09-22T03:00:00+08:00")

    def test_delete_requires_device_confirmed_disable(self):
        self.save()
        self.ack()
        with self.assertRaises(HTTPException):
            self.call("DELETE", "/api/devices/{device_id}", device_id="dev-1")
        self.save(version=1, enabled=False)
        with self.assertRaises(HTTPException):
            self.call("DELETE", "/api/devices/{device_id}", device_id="dev-1")
        self.ack()
        self.assertEqual(self.call("DELETE", "/api/devices/{device_id}", device_id="dev-1"), {"ok": True})

    def test_v8_upgrade_backs_up_and_preserves_existing_data(self):
        path = self.settings.db_path.parent / "v8.db"
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript(Database._SCHEMA_SQL)
            Database(path)._upgrade_v8(conn, existing=False)
            conn.execute("INSERT INTO devices(device_id,alias,created_at,updated_at) VALUES ('legacy','kept','t','t')")
        upgraded = Database(path)
        upgraded.init()
        upgraded.init()
        self.assertEqual(upgraded.get_device("legacy")["alias"], "kept")
        self.assertEqual(upgraded.get_device("legacy")["reboot_schedule_json"], "{}")
        backups = list(path.parent.glob("v8.before-v9-*.db"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 8)
            self.assertEqual(conn.execute("SELECT alias FROM devices").fetchone()[0], "kept")
