from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.db import Database

TOPIC = "air8000/dev-1/up/sms_received"


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }


class DeadLetterMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _v9_database(self) -> Path:
        path = self.root / "v9.db"
        schema = (Path(__file__).parent / "fixtures/schema_v9.sql").read_text(
            encoding="utf-8"
        )
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript(schema)
            conn.execute(
                "INSERT INTO devices(device_id,created_at,updated_at) "
                "VALUES ('old','2026-01-01','2026-01-01')"
            )
        return path

    def test_v9_database_gains_dead_letter_table_additively(self) -> None:
        path = self._v9_database()
        with closing(sqlite3.connect(path)) as conn:
            before = _tables(conn)
        self.assertNotIn("mqtt_dead_letters", before)

        Database(path).init()

        with closing(sqlite3.connect(path)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 10)
            self.assertEqual(_tables(conn), before | {"mqtt_dead_letters"})
            self.assertEqual(
                conn.execute("SELECT device_id FROM devices").fetchall(), [("old",)]
            )
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(mqtt_dead_letters)")
            }
        self.assertTrue(
            {
                "id",
                "dedupe_key",
                "topic",
                "device_id",
                "payload_json",
                "error",
                "count",
                "created_at",
                "last_seen",
            }
            <= columns
        )
        backups = list(self.root.glob("v9.before-v10-*.db"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 9)

        # Re-opening an upgraded database is a no-op.
        Database(path).init()
        self.assertEqual(len(list(self.root.glob("v9.before-v10-*.db"))), 1)

    def test_fresh_database_starts_at_v10_with_dead_letter_table(self) -> None:
        path = self.root / "fresh.db"
        Database(path).init()
        with closing(sqlite3.connect(path)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 10)
            self.assertIn("mqtt_dead_letters", _tables(conn))


class DeadLetterStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "test.db")
        self.db.init()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def rows(self) -> list[dict]:
        return self.db._query("SELECT * FROM mqtt_dead_letters ORDER BY id")

    def test_replay_with_same_stable_id_updates_count_instead_of_inserting(self) -> None:
        payload = {"message_id": "m1", "content": "x"}
        self.db.record_mqtt_dead_letter(TOPIC, payload, "TypeError: boom")
        self.db.record_mqtt_dead_letter(TOPIC, payload, "TypeError: boom again")
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["count"], 2)
        self.assertEqual(rows[0]["error"], "TypeError: boom again")
        self.assertEqual(rows[0]["device_id"], "dev-1")
        self.assertEqual(self.db.mqtt_dead_letter_count(), 1)

        self.db.record_mqtt_dead_letter(TOPIC, {"message_id": "m2"}, "KeyError")
        self.assertEqual(self.db.mqtt_dead_letter_count(), 2)

    def test_payload_without_stable_id_dedupes_by_content_hash(self) -> None:
        topic = "air8000/dev-1/up/device_error"
        self.db.record_mqtt_dead_letter(topic, {"a": 1, "b": 2}, "e")
        self.db.record_mqtt_dead_letter(topic, {"b": 2, "a": 1}, "e")
        self.db.record_mqtt_dead_letter(topic, {"a": 2}, "e")
        counts = [row["count"] for row in self.rows()]
        self.assertEqual(counts, [2, 1])

    def test_secrets_are_not_stored(self) -> None:
        self.db.record_mqtt_dead_letter(
            TOPIC,
            {"message_id": "s", "auth": {"token": "t0k"}, "password": "pw", "ok": 1},
            "TypeError",
        )
        stored = json.loads(self.rows()[0]["payload_json"])
        self.assertEqual(stored, {"message_id": "s", "ok": 1})

    def test_size_cap_keeps_most_recent_rows(self) -> None:
        with patch.object(Database, "MAX_MQTT_DEAD_LETTERS", 3):
            for index in range(5):
                self.db.record_mqtt_dead_letter(TOPIC, {"message_id": f"m{index}"}, "e")
        ids = [json.loads(row["payload_json"])["message_id"] for row in self.rows()]
        self.assertEqual(ids, ["m2", "m3", "m4"])

    def test_delete_device_removes_its_dead_letters(self) -> None:
        self.db.upsert_device({"device_id": "dev-1", "device_model": "air8000"})
        self.db.record_mqtt_dead_letter(TOPIC, {"message_id": "a"}, "e")
        self.db.record_mqtt_dead_letter("air8000/dev-2/up/sms_received", {"message_id": "b"}, "e")
        self.assertTrue(self.db.delete_device("dev-1"))
        self.assertEqual([row["device_id"] for row in self.rows()], ["dev-2"])

    def test_mqtt_service_routes_poison_pill_to_dead_letters_without_looping(self) -> None:
        from types import SimpleNamespace
        from backend.config import Settings
        from backend.mqtt_service import MqttService

        settings = Settings(
            db_path=self.db.path,
            mqtt_enabled=True,
            mqtt_host="127.0.0.1",
            mqtt_port=1883,
            mqtt_username="",
            mqtt_password="",
            mqtt_client_id="dead-letter-test",
            mqtt_tls=False,
            mqtt_qos=1,
            default_device_model="air8000",
            command_token="tok",
            public_base_url="http://127.0.0.1",
            allow_insecure_defaults=True,
        )

        def fail_type_error(_topic: str, _payload: dict) -> None:
            raise TypeError("unexpected payload shape")

        svc = MqttService(
            settings,
            fail_type_error,
            on_dead_letter=self.db.record_mqtt_dead_letter,
        )
        acked = []
        client = SimpleNamespace(ack=lambda mid, qos: acked.append((mid, qos)) or 0)
        msg = SimpleNamespace(
            topic=TOPIC,
            payload=b'{"message_id":"poison-1","content":"hi"}',
            mid=42,
            qos=1,
        )
        svc._on_message(client, None, msg)
        self.assertEqual(acked, [(42, 1)])
        self.assertEqual(svc.dead_letters, 1)
        self.assertEqual(self.db.mqtt_dead_letter_count(), 1)
        self.assertIn("TypeError", self.rows()[0]["error"])

        # Persistent unexpected error hits retry limit and moves to dead letters.
        calls = 0

        def fail_runtime(_topic: str, _payload: dict) -> None:
            nonlocal calls
            calls += 1
            raise RuntimeError("persistent boom")

        svc2 = MqttService(
            settings,
            fail_runtime,
            on_dead_letter=self.db.record_mqtt_dead_letter,
            max_ingest_retries=2,
        )
        msg2 = SimpleNamespace(
            topic=TOPIC,
            payload=b'{"message_id":"poison-2","content":"hi"}',
            mid=43,
            qos=1,
        )
        with patch.object(svc2._stop, "wait", return_value=False):
            svc2._on_message(client, None, msg2)
        self.assertEqual(calls, 2)
        self.assertEqual(acked[-1], (43, 1))
        self.assertEqual(self.db.mqtt_dead_letter_count(), 2)


if __name__ == "__main__":
    unittest.main()
