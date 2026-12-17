from __future__ import annotations
from datetime import datetime, timedelta
from backend.db import ASIA_SHANGHAI

from backend.main import (
    ScheduledSmsPatch,
    ScheduledSmsRequest,
)
from backend.scheduled_sms_service import (
    run_scheduled_sms_once as _run_scheduled_sms_once,
)
from backend.tests.helpers import ApiTestCase


class ScheduledSmsTests(ApiTestCase):
    def ack_latest_sync(self, success=True):
        payload = self.mqtt.published[-1][1]
        self.emit(
            "air8000/dev-1/up/command_result",
            {
                "command_id": payload["command_id"],
                "success": success,
                "sync_version": payload["args"]["sync_version"],
            },
        )

    def setUp(self) -> None:
        super().setUp()
        self.emit(
            "air8000/dev-1/up/status",
            {"event": "status", "device_id": "dev-1", "ts": 1779288000,
             "sim_identity_protocol": 1, "schedule_result_protocol": 2, "sim_id": 0, "iccid": "card-0",
             "sim_slots": [{"sim_id": 0, "iccid": "card-0", "present": True, "active": True},
                           {"sim_id": 1, "iccid": "card-1", "present": True, "active": False}]},
        )

    def test_scheduled_sms_create_defaults_and_run_now(self) -> None:
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="giffgaff keepalive",
                device_id="dev-1",
                sim_id=0,
                receiver="+447500000000",
                content="keepalive",
            ),
        )
        self.assertTrue(task["enabled"])
        self.assertEqual(task["interval_days"], 180)
        self.assertEqual(task["execution_mode"], "backend")
        self.assertIn("next_run_at", task)
        self.assertEqual(len(self.mqtt.published), 0)

        result = self.call(
            "POST", "/api/scheduled-sms/{task_id}/run-now", task_id=task["id"]
        )
        self.assertTrue(result["ok"])
        self.assertEqual(len(self.mqtt.published), 1)
        device_id, payload = self.mqtt.published[0]
        self.assertEqual(device_id, "dev-1")
        self.assertEqual(payload["command"], "send_sms")
        self.assertEqual(payload["args"]["sim_id"], 0)
        self.assertEqual(payload["args"]["schedule_task_id"], task["id"])

    def test_scheduled_sms_due_worker_publishes_command(self) -> None:
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="hahasim reminder",
                device_id="dev-1",
                sim_id=1,
                receiver="+85250000000",
                content="reminder",
                next_run_at=(datetime.now(ASIA_SHANGHAI) - timedelta(minutes=1)).isoformat(),
            ),
        )
        count = _run_scheduled_sms_once(self.db, self.mqtt, self.settings)
        self.assertEqual(count, 1)
        self.assertEqual(self.mqtt.published[0][1]["command"], "send_sms")
        updated = self.call("GET", "/api/scheduled-sms")["items"][0]
        self.assertEqual(updated["id"], task["id"])
        self.assertEqual(updated["last_status"], "published")

    def test_fast_sms_result_preserves_terminal_status(self) -> None:
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="fast result",
                device_id="dev-1",
                receiver="+100",
                content="hello",
                next_run_at=(datetime.now(ASIA_SHANGHAI) - timedelta(minutes=1)).isoformat(),
            ),
        )

        def publish_with_immediate_result(device_id, payload, **_kwargs):
            self.emit(
                f"air8000/{device_id}/up/sms_sent",
                {
                    "event": "sms_sent",
                    "device_id": device_id,
                    "message_id": "fast-message",
                    "iccid": payload["args"]["expected_iccid"],
                    "command_id": payload["command_id"],
                    "schedule_task_id": payload["args"]["schedule_task_id"],
                    "success": True,
                    "status": "sent",
                },
            )
            return True, None

        self.mqtt.publish_command = publish_with_immediate_result
        self.assertEqual(_run_scheduled_sms_once(self.db, self.mqtt, self.settings), 1)
        updated = self.db.get_scheduled_sms_task(task["id"])
        self.assertEqual(updated["last_status"], "succeeded")

    def test_scheduled_sms_device_mode_syncs_to_device(self) -> None:
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="device local",
                device_id="dev-1",
                sim_id=0,
                receiver="+100",
                content="hello",
                execution_mode="device",
            ),
        )
        self.assertEqual(task["execution_mode"], "device")
        self.assertEqual(len(self.mqtt.published), 1)
        payload = self.mqtt.published[0][1]
        self.assertEqual(payload["command"], "scheduled_sms_sync")
        self.assertEqual(payload["args"]["tasks"][0]["id"], task["id"])

        run_now = self.call(
            "POST", "/api/scheduled-sms/{task_id}/run-now", task_id=task["id"]
        )
        self.assertTrue(run_now["ok"])
        self.assertEqual(run_now["command"]["command"], "send_sms")
        self.assertEqual(run_now["task"]["next_run_at"], task["next_run_at"])

        patched = self.call(
            "PATCH",
            "/api/scheduled-sms/{task_id}",
            task_id=task["id"],
            req=ScheduledSmsPatch(enabled=False),
        )
        self.assertFalse(patched["enabled"])
        self.assertEqual(self.mqtt.published[-1][1]["command"], "scheduled_sms_sync")
        self.assertEqual(self.mqtt.published[-1][1]["args"]["tasks"], [])

    def test_scheduled_sms_air724ug_forces_sim_zero(self) -> None:
        self.emit(
            "air724ug/dev-724/up/status",
            {"event": "status", "device_id": "dev-724", "sim_id": 0},
        )
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="single sim",
                device_id="dev-724",
                sim_id=1,
                receiver="+100",
                content="hello",
            ),
        )
        self.assertEqual(task["sim_id"], 0)

    def test_failed_device_sync_is_retried_on_next_boot(self) -> None:
        self.mqtt._publish_fail = True
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="retry sync",
                device_id="dev-1",
                receiver="+100",
                content="hello",
                execution_mode="device",
            ),
        )
        self.assertTrue(self.db.get_scheduled_sms_task(task["id"])["sync_pending"])
        self.mqtt._publish_fail = False
        self.emit(
            "air8000/dev-1/up/boot",
            {"event": "boot", "device_id": "dev-1", "ts": 1779289000},
        )
        self.assertTrue(self.db.get_scheduled_sms_task(task["id"])["sync_pending"])
        self.ack_latest_sync()
        self.assertFalse(self.db.get_scheduled_sms_task(task["id"])["sync_pending"])
        self.assertIn(
            "scheduled_sms_sync",
            [payload["command"] for _device_id, payload in self.mqtt.published],
        )

    def test_failed_device_sync_is_retried_on_next_status(self) -> None:
        self.mqtt._publish_fail = True
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="status retry",
                device_id="dev-1",
                receiver="+100",
                content="hello",
                execution_mode="device",
            ),
        )
        self.mqtt._publish_fail = False
        self.emit(
            "air8000/dev-1/up/status",
            {"event": "status", "device_id": "dev-1", "signal": 20},
        )
        self.assertTrue(self.db.get_scheduled_sms_task(task["id"])["sync_pending"])
        self.ack_latest_sync()
        self.assertFalse(self.db.get_scheduled_sms_task(task["id"])["sync_pending"])
        self.assertEqual(self.mqtt.published[-1][1]["command"], "scheduled_sms_sync")

    def test_device_sync_result_failure_restores_pending_state(self) -> None:
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="negative acknowledgement",
                device_id="dev-1",
                receiver="+100",
                content="hello",
                execution_mode="device",
            ),
        )
        sync_payload = self.mqtt.published[-1][1]
        self.assertTrue(self.db.device_schedule_sync_pending("dev-1"))
        self.emit(
            "air8000/dev-1/up/command_result",
            {
                "event": "command_result",
                "device_id": "dev-1",
                "command_id": sync_payload["command_id"],
                "success": False,
                "error": "unsupported schedule format",
            },
        )
        self.assertTrue(self.db.device_schedule_sync_pending("dev-1"))
        self.emit(
            "air8000/dev-1/up/status",
            {"event": "status", "device_id": "dev-1", "signal": 21},
        )
        self.assertTrue(self.db.get_scheduled_sms_task(task["id"])["sync_pending"])
        self.ack_latest_sync()
        self.assertFalse(self.db.get_scheduled_sms_task(task["id"])["sync_pending"])
        self.assertEqual(self.mqtt.published[-1][1]["command"], "scheduled_sms_sync")

    def test_scheduled_result_cannot_cross_device_boundary(self) -> None:
        self.emit(
            "air8000/dev-2/up/status",
            {"event": "status", "device_id": "dev-2", "signal": 10},
        )
        task = self.call(
            "POST",
            "/api/scheduled-sms",
            req=ScheduledSmsRequest(
                name="isolated",
                device_id="dev-1",
                receiver="+100",
                content="hello",
            ),
        )
        result = self.call(
            "POST", "/api/scheduled-sms/{task_id}/run-now", task_id=task["id"]
        )
        self.emit(
            "air8000/dev-2/up/sms_sent",
            {
                "event": "sms_sent",
                "device_id": "dev-1",
                "message_id": "wrong-device",
                "command_id": result["command"]["command_id"],
                "schedule_task_id": task["id"],
                "success": True,
                "status": "sent",
            },
        )
        self.assertEqual(
            self.db.get_scheduled_sms_task(task["id"])["last_status"],
            "published",
        )
