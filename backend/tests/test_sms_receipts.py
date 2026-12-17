import sqlite3
from unittest.mock import patch

from backend.tests.helpers import ApiTestCase


class SmsReceiptTests(ApiTestCase):
    def channel(self, name="first"):
        return self.db.create_notification_channel(
            name, "feishu", True, {"url": f"https://{name}.invalid"}, events=["sms_received"]
        )

    def receive(self, **extra):
        self.emit("air8000/dev-1/up/sms_received", {
            "message_id": "durable-1", "receipt_protocol": 1,
            "content": "long SMS " * 1000, **extra,
        })

    def receipt(self):
        return self.mqtt.published[-1][1]["args"]

    def test_receipt_only_after_transaction_and_recover_lost_ack(self):
        self.channel()
        with patch.object(self.db, "enqueue_notification_deliveries", side_effect=sqlite3.OperationalError("full")):
            with self.assertRaises(sqlite3.OperationalError):
                self.receive()
        self.assertEqual(self.db.list_sms()[1], 0)
        self.assertEqual(self.mqtt.published, [])
        self.mqtt._publish_fail = True
        self.receive()
        self.assertEqual(self.db.list_sms()[1], 1)
        self.assertEqual(self.mqtt.published, [])
        self.mqtt._publish_fail = False
        self.receive()
        self.assertEqual(self.receipt(), {"message_id": "durable-1", "stored": True, "notification": "pending"})
        self.assertEqual(len(self.db._query("SELECT * FROM notification_deliveries")), 1)
        self.assertEqual(self.db.list_commands()[1], 0)

    def test_notification_ack_waits_for_all_channels_and_survives_replay(self):
        self.channel()
        self.channel("second")
        self.receive()
        dispatcher = self.app.state.notification_dispatcher
        with patch.object(dispatcher.manager, "send_to_channel"):
            dispatcher.run_once()
            self.assertEqual(self.receipt()["notification"], "pending")
            dispatcher.run_once()
        self.assertEqual(self.receipt()["notification"], "delivered")
        self.receive()
        self.assertEqual(self.receipt()["notification"], "delivered")

    def test_fallback_report_suppresses_cloud_jobs_and_old_replay_cannot_undo_it(self):
        self.channel()
        self.receive(fallback_state="sent")
        self.assertEqual(self.receipt()["notification"], "fallback")
        self.assertEqual(self.db._query("SELECT status FROM notification_deliveries")[0]["status"], "suppressed")
        self.assertFalse(self.app.state.notification_dispatcher.run_once())
        self.receive()
        self.assertEqual(self.receipt()["notification"], "fallback")
        self.assertEqual(self.db.list_sms()[1], 1)

    def test_inflight_failure_after_fallback_does_not_restart_cloud_delivery(self):
        self.channel()
        self.receive()
        item = self.db.claim_notification_delivery()
        self.receive(fallback_state="sent")
        self.db.finish_notification_delivery(item, "timeout")
        self.assertEqual(self.db._query("SELECT status FROM notification_deliveries")[0]["status"], "suppressed")

    def test_legacy_sms_and_empty_channel_selection(self):
        self.emit("air8000/dev-1/up/sms_received", {"message_id": "legacy", "content": "old"})
        self.assertEqual(self.mqtt.published, [])
        self.receive()
        self.assertEqual(self.receipt()["notification"], "not_requested")

    def test_failed_fallback_is_acknowledged_and_visible_without_claiming_success(self):
        self.channel()
        self.receive()
        self.db._execute("UPDATE notification_deliveries SET status='failed',attempts=3")
        self.receive(fallback_state="failed")
        self.assertEqual(self.receipt()["notification"], "failed")
        self.assertEqual(self.receipt()["fallback_state"], "failed")
        self.assertEqual(self.db.list_sms()[0][0]["notification_status"], "failed")
