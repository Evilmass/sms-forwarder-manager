import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import Mock

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.db import ASIA_SHANGHAI, Database, now_shanghai
from backend.schemas import ScheduledSmsRequest, ScheduledSmsPatch, ScheduledSmsResolution, CommandRequest
from backend.scheduled_sms_service import run_scheduled_sms_once
from backend.commands_service import normalize_command_request
from backend.tests.helpers import ApiTestCase


class CoreFeaturesTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.observe()

    def observe(self, device="dev-1", iccid="card-0", slot=0, **extra):
        self.emit(f"air8000/{device}/up/status", {
            "sim_id": slot, "iccid": iccid, "sim_ready": True,
            "sim_identity_protocol": 1, "schedule_result_protocol": 2,
            "sim_priority_protocol": 1, **extra,
        })

    def task(self, **extra):
        return self.call("POST", "/api/scheduled-sms", req=ScheduledSmsRequest(
            name="keepalive", device_id="dev-1", receiver="10001", content="test",
            next_run_at=(datetime.now(ASIA_SHANGHAI) - timedelta(minutes=1)).isoformat(), **extra))

    def result(self, task, **extra):
        command = self.mqtt.published[-1][1]
        self.emit("air8000/dev-1/up/sms_sent", {
            "message_id": f"sms-{command['command_id']}", "command_id": command["command_id"],
            "schedule_task_id": task["id"], "schedule_task_uuid": task["uuid"],
            "iccid": "card-0", **extra,
        })

    def test_known_unsent_failure_retries_and_success_resets_cycle(self):
        task = self.task()
        self.assertEqual(task["expected_iccid"], "card-0")
        self.assertEqual(run_scheduled_sms_once(self.db, self.mqtt, self.settings), 1)
        first = self.mqtt.published[-1][1]["command_id"]
        self.result(task, status="failed", retryable=True, error="SIM not ready")
        retry = self.db.get_scheduled_sms_task(task["id"])
        self.assertEqual(retry["retry_count"], 1)
        self.assertIsNone(retry["paused_reason"])
        self.assertLess(datetime.fromisoformat(retry["next_run_at"]), datetime.now(ASIA_SHANGHAI) + timedelta(hours=2))
        self.db._execute("UPDATE scheduled_sms_tasks SET next_run_at=? WHERE id=?", ((datetime.now(ASIA_SHANGHAI)-timedelta(seconds=1)).isoformat(), task["id"]))
        run_scheduled_sms_once(self.db, self.mqtt, self.settings)
        self.assertNotEqual(self.mqtt.published[-1][1]["command_id"], first)
        self.result(task, status="sent", success=True)
        done = self.db.get_scheduled_sms_task(task["id"])
        self.assertEqual(done["retry_count"], 0)
        self.assertTrue(done["last_success_at"])
        self.assertEqual(self.db.get_sim_card("card-0")["last_success_at"], done["last_success_at"])

    def test_unknown_pauses_until_explicit_resolution(self):
        task = self.task()
        run_scheduled_sms_once(self.db, self.mqtt, self.settings)
        self.result(task, status="unknown", error="timeout")
        self.assertEqual(self.db.get_scheduled_sms_task(task["id"])["paused_reason"], "unknown")
        self.assertEqual(run_scheduled_sms_once(self.db, self.mqtt, self.settings), 0)
        with self.assertRaises(HTTPException):
            self.call("PATCH", "/api/scheduled-sms/{task_id}", task_id=task["id"], req=ScheduledSmsPatch(next_run_at=now_shanghai()))
        fixed = self.call("POST", "/api/scheduled-sms/{task_id}/resolve", task_id=task["id"],
                          req=ScheduledSmsResolution(outcome="not_sent", note="receiver checked"))
        self.assertIsNone(fixed["paused_reason"])
        self.assertIn("receiver checked", fixed["resolution_note"])
        self.assertEqual(run_scheduled_sms_once(self.db, self.mqtt, self.settings), 1)

    def test_swap_pauses_task_and_inactive_cache_cannot_reverse_migration(self):
        task = self.task()
        self.observe(iccid="replacement")
        self.assertEqual(self.db.get_scheduled_sms_task(task["id"])["paused_reason"], "card_changed")
        self.assertEqual(run_scheduled_sms_once(self.db, self.mqtt, self.settings), 0)
        self.observe(device="dev-2")
        self.observe(iccid="replacement", sim_slots=[{"sim_id":1,"iccid":"card-0","present":True,"active":False}])
        self.assertEqual(self.db.get_sim_card("card-0")["device_id"], "dev-2")
        moved = self.call("PATCH", "/api/scheduled-sms/{task_id}", task_id=task["id"],
                          req=ScheduledSmsPatch(device_id="dev-2", sim_id=0, expected_iccid="card-0"))
        self.assertIsNone(moved["paused_reason"])
        self.assertEqual(moved["device_id"], "dev-2")

    def test_unverified_and_old_firmware_tasks_stay_paused(self):
        self.emit("air724ug/old/up/status", {"sim_id":0, "iccid":"old-card"})
        task = self.call("POST", "/api/scheduled-sms", req=ScheduledSmsRequest(name="old", device_id="old", receiver="10001", content="test"))
        self.assertEqual(task["paused_reason"], "firmware_upgrade_required")
        self.assertIsNone(self.db.claim_scheduled_sms_task(task["id"]))
        with self.assertRaises(HTTPException):
            self.call("POST", "/api/scheduled-sms/{task_id}/run-now", task_id=task["id"])

    def test_overdue_alerts_repeat_daily_and_do_not_send(self):
        task = self.task()
        self.db._execute("UPDATE scheduled_sms_tasks SET deadline_at='2000-01-01T00:00:00+08:00' WHERE id=?", (task["id"],))
        alert = Mock()
        run_scheduled_sms_once(self.db, self.mqtt, self.settings, alert)
        self.assertEqual(self.mqtt.published, [])
        self.assertEqual(self.db.get_scheduled_sms_task(task["id"])["paused_reason"], "deadline_exceeded")
        count = alert.call_count
        run_scheduled_sms_once(self.db, self.mqtt, self.settings, alert)
        self.assertEqual(alert.call_count, count)
        self.db._execute("UPDATE scheduled_sms_tasks SET last_alert_at='2000-01-01' WHERE id=?", (task["id"],))
        run_scheduled_sms_once(self.db, self.mqtt, self.settings, alert)
        self.assertEqual(alert.call_count, count+1)

    def test_priority_validation(self):
        command, args = normalize_command_request(CommandRequest(command="prioritize_sim", args={"sim_id":1,"duration_seconds":120}))
        self.assertEqual((command,args["duration_seconds"]), ("prioritize_sim",120))
        with self.assertRaises(HTTPException):
            normalize_command_request(CommandRequest(command="prioritize_sim", args={"sim_id":1,"duration_seconds":3600}))

    def test_inflight_edits_and_missing_identity_success_are_blocked(self):
        task = self.task()
        run_scheduled_sms_once(self.db, self.mqtt, self.settings)
        with self.assertRaises(HTTPException):
            self.call("PATCH", "/api/scheduled-sms/{task_id}", task_id=task["id"], req=ScheduledSmsPatch(content="changed"))
        self.result(task, status="sent", iccid="other-card")
        current = self.db.get_scheduled_sms_task(task["id"])
        self.assertEqual(current["paused_reason"], "unknown")
        self.assertIsNone(current["last_success_at"])

    def test_firmware_downgrade_does_not_inherit_previous_capabilities(self):
        task = self.task()
        self.emit("air8000/dev-1/up/boot", {"version":"old-firmware"})
        run_scheduled_sms_once(self.db, self.mqtt, self.settings)
        self.assertEqual(self.mqtt.published, [])
        self.assertEqual(self.db.get_scheduled_sms_task(task["id"])["paused_reason"], "firmware_upgrade_required")
        self.assertNotIn("sim_identity_protocol", json.loads(self.db.get_device("dev-1")["raw_json"]))

    def test_name_only_edit_does_not_resume_paused_single_sim_task(self):
        self.emit("air724ug/single/up/status", {"sim_id":0, "iccid":"single-card", "sim_identity_protocol":1, "schedule_result_protocol":2})
        task = self.call("POST", "/api/scheduled-sms", req=ScheduledSmsRequest(name="single", device_id="single", receiver="10001", content="test"))
        self.db._execute("UPDATE scheduled_sms_tasks SET paused_reason='send_failed' WHERE id=?", (task["id"],))
        edited = self.call("PATCH", "/api/scheduled-sms/{task_id}", task_id=task["id"], req=ScheduledSmsPatch(name="renamed"))
        self.assertEqual(edited["paused_reason"], "send_failed")
        self.assertEqual(edited["next_run_at"], task["next_run_at"])

    def test_device_results_validate_fields_and_order_attempts_within_cycle(self):
        task = self.task(execution_mode="device")
        due = int(datetime.fromisoformat(task["cycle_due_at"]).timestamp())
        payload = {"device_id":"dev-1", "schedule_task_uuid":task["uuid"], "revision":task["revision"],
                   "execution_id":"attempt-1", "schedule_result_protocol":2, "scheduled_ts":due,
                   "next_run_ts":due+60, "attempt_no":1, "retry_count":1, "cycle_due_ts":due,
                   "deadline_ts":due+86400, "result_status":"failed", "retryable":True}
        self.assertFalse(self.db.update_scheduled_sms_result({**payload, "deadline_ts":"broken"}))
        self.assertFalse(self.db.update_scheduled_sms_result({**payload, "next_run_ts":10**40}))
        self.assertTrue(self.db.update_scheduled_sms_result(payload))
        self.assertFalse(self.db.update_scheduled_sms_result(payload))
        self.assertTrue(self.db.update_scheduled_sms_result({**payload, "execution_id":"attempt-2", "attempt_no":2,
            "result_status":"success", "success":True, "retry_count":0, "iccid":"card-0", "last_success_ts":due+60,
            "next_run_ts":due+86400, "cycle_due_ts":due+86400, "deadline_ts":due+172800}))
        current = self.db.get_scheduled_sms_task(task["id"])
        self.assertTrue(current["last_success_at"])
        self.assertFalse(self.db.update_scheduled_sms_result(payload))
        self.assertEqual(self.db.get_scheduled_sms_task(task["id"])["last_execution_id"], "attempt-2")

    def test_card_migration_waits_for_old_executor_ack(self):
        task = self.task(execution_mode="device")
        self.observe(device="dev-2")
        moved = self.call("PATCH", "/api/scheduled-sms/{task_id}", task_id=task["id"],
            req=ScheduledSmsPatch(device_id="dev-2", expected_iccid="card-0"))
        self.assertEqual(moved["handoff_device_id"], "dev-1")
        self.assertEqual(self.db.list_device_scheduled_sms_tasks("dev-2"), [])
        old = next(payload for device, payload in reversed(self.mqtt.published) if device == "dev-1")
        self.assertEqual(old["args"]["tasks"], [])
        self.emit("air8000/dev-1/up/command_result", {"command_id":old["command_id"], "success":True, "sync_version":old["args"]["sync_version"]})
        self.assertIsNone(self.db.get_scheduled_sms_task(task["id"])["handoff_device_id"])
        self.assertEqual(len(self.db.list_device_scheduled_sms_tasks("dev-2")), 1)

    def test_extra_device_send_keeps_local_schedule_unchanged(self):
        task = self.task(execution_mode="device")
        self.call("POST", "/api/scheduled-sms/{task_id}/run-now", task_id=task["id"])
        self.result(task, status="sent")
        current = self.db.get_scheduled_sms_task(task["id"])
        self.assertEqual(current["next_run_at"], task["next_run_at"])
        self.assertIsNone(current["last_success_at"])

    def test_new_routes_require_authentication(self):
        with TestClient(self.app) as client:
            self.assertEqual(client.get("/api/sim-cards").status_code, 401)
            self.assertEqual(client.patch("/api/sim-cards/card-0", json={"alias":"x"}).status_code, 401)
            self.assertEqual(client.post("/api/scheduled-sms/1/resolve", json={"outcome":"sent", "note":"checked"}).status_code, 401)

    def test_failure_receipts_deduplicate_alert_and_missing_result_alerts_early(self):
        self.db.create_notification_channel("alerts", "feishu", True, {"url":"https://example.invalid"}, events=["scheduled_sms_failed"])
        task = self.task()
        run_scheduled_sms_once(self.db, self.mqtt, self.settings)
        command = self.mqtt.published[-1][1]
        self.result(task, status="failed", retryable=False)
        self.emit("air8000/dev-1/up/command_result", {"command_id":command["command_id"], "schedule_task_id":task["id"], "success":False})
        self.assertEqual(len(self.db._query("SELECT * FROM notification_deliveries WHERE event_type='scheduled_sms_failed'")), 1)
        other = self.task()
        run_scheduled_sms_once(self.db, self.mqtt, self.settings)
        self.db._execute("UPDATE commands SET created_at='2000-01-01T00:00:00+08:00' WHERE command_id=?", (self.mqtt.published[-1][1]["command_id"],))
        alert = Mock()
        run_scheduled_sms_once(self.db, self.mqtt, self.settings, alert)
        self.assertEqual(self.db.get_scheduled_sms_task(other["id"])["paused_reason"], "unknown")
        self.assertTrue(any(call.args[0]["id"] == other["id"] for call in alert.call_args_list))

    def test_v7_upgrade_preserves_business_data_and_backs_up_before_pausing(self):
        path = self.settings.db_path.parent / "v7.db"
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript(Database._SCHEMA_SQL)
            conn.execute("PRAGMA user_version=7")
            conn.execute("INSERT INTO scheduled_sms_tasks(uuid,name,device_id,receiver,next_run_at,created_at,updated_at) VALUES ('stable','existing','dev-1','10001',?,?,?)", (now_shanghai(),)*3)
        upgraded = Database(path)
        upgraded.init()
        preserved = upgraded.get_scheduled_sms_task(1)
        self.assertEqual((preserved["uuid"],preserved["paused_reason"]), ("stable","identity_unverified"))
        backups = list(path.parent.glob("v7.before-v8-*.db"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 7)
            self.assertEqual(conn.execute("SELECT uuid FROM scheduled_sms_tasks").fetchone()[0], "stable")
