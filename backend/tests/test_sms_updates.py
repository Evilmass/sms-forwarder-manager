from fastapi.testclient import TestClient

from backend.tests.helpers import ApiTestCase


class SmsUpdatesTests(ApiTestCase):
    def test_cursor_baseline_counts_inbound_and_deduplicates_replays(self):
        self.assertEqual(self.db.sms_updates(), {"latest_id": 0, "new_count": 0})
        self.emit("air8000/dev-1/up/sms_received", {"message_id": "old", "content": "history"})
        baseline = self.db.sms_updates()
        self.assertEqual(baseline["new_count"], 0)
        cursor = baseline["latest_id"]
        self.emit("air8000/dev-1/up/sms_sent", {"message_id": "out", "content": "outgoing"})
        self.assertEqual(self.db.sms_updates(cursor), {"latest_id": cursor, "new_count": 0})
        for index in range(25):
            payload = {"message_id": f"new-{index}", "content": "new"}
            self.emit("air8000/dev-1/up/sms_received", payload)
            self.emit("air8000/dev-1/up/sms_received", dict(payload))
        updates = self.db.sms_updates(cursor)
        self.assertEqual(updates["new_count"], 25)
        self.assertGreater(updates["latest_id"], cursor)
        self.assertEqual(self.db.sms_updates(updates["latest_id"])["new_count"], 0)

    def test_old_timestamps_and_history_deletion_do_not_hide_new_arrivals(self):
        self.emit("air8000/dev-1/up/sms_received", {"message_id": "old"})
        cursor = self.db.sms_updates()["latest_id"]
        self.emit("air8000/dev-1/up/sms_received", {"message_id": "delayed"})
        self.db._execute("UPDATE sms_messages SET created_at = '2020-01-01T00:00:00+08:00' WHERE id > ?", (cursor,))
        self.db._execute("DELETE FROM sms_messages WHERE id <= ?", (cursor,))
        self.assertEqual(self.db.sms_updates(cursor)["new_count"], 1)

    def test_endpoint_requires_auth_validates_cursor_and_disables_caching(self):
        with TestClient(self.app) as client:
            self.assertEqual(client.get("/api/sms/updates").status_code, 401)
            login = client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
            self.assertEqual(login.status_code, 200)
            headers = {"Authorization": f"Bearer {login.json()['auth_token']}"}
            response = client.get("/api/sms/updates", headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"latest_id": 0, "new_count": 0})
            self.assertEqual(response.headers["cache-control"], "no-store")
            for cursor in ("-1", "invalid", "999999999999999999999"):
                self.assertEqual(client.get("/api/sms/updates", params={"after_id": cursor}, headers=headers).status_code, 422)
