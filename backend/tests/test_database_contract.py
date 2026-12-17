from __future__ import annotations

import sqlite3
import tempfile
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from backend.db import Database, now_shanghai

ACTIVE_TABLES = {
    "devices",
    "sms_messages",
    "commands",
    "scheduled_sms_tasks",
    "notification_channels",
    "login_attempts",
    "notification_deliveries",
    "sim_cards",
    "mqtt_dead_letters",
}


def _user_tables(path: Path) -> set[str]:
    with closing(sqlite3.connect(path)) as conn, conn:
        return {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        }


def _assert_healthy_sqlite(test: unittest.TestCase, path: Path) -> None:
    test.assertTrue(path.is_file(), f"missing SQLite file: {path}")
    with closing(sqlite3.connect(path)) as conn, conn:
        test.assertEqual(conn.execute("PRAGMA quick_check").fetchone()[0], "ok")


class DatabaseSchemaContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_fresh_database_contains_only_the_active_tables(self) -> None:
        path = self.root / "fresh.db"

        Database(path).init()

        self.assertEqual(_user_tables(path), ACTIVE_TABLES)
        _assert_healthy_sqlite(self, path)
        with closing(sqlite3.connect(path)) as conn, conn:
            self.assertEqual(
                int(conn.execute("PRAGMA user_version").fetchone()[0]),
                Database.SCHEMA_VERSION,
            )

    def test_obsolete_schema_is_rejected_instead_of_migrated(self) -> None:
        path = self.root / "obsolete.db"
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript(
                "CREATE TABLE devices (id INTEGER PRIMARY KEY, device_id TEXT);"
            )

        with self.assertRaises(RuntimeError):
            Database(path).init()


class DatabaseBackupAndTransactionContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / "contract.db"
        self.db = Database(self.path)
        self.db.init()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _insert_device_graph(self, device_id: str) -> None:
        timestamp = now_shanghai()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute(
                "INSERT INTO devices "
                "(device_id, created_at, updated_at, raw_json) VALUES (?, ?, ?, '{}')",
                (device_id, timestamp, timestamp),
            )
            conn.execute(
                "INSERT INTO sms_messages "
                "(device_id, direction, content, created_at, raw_json) "
                "VALUES (?, 'inbound', 'sms', ?, '{}')",
                (device_id, timestamp),
            )
            conn.execute(
                "INSERT INTO commands "
                "(command_id, device_id, command, status, payload_json, created_at, updated_at) "
                "VALUES (?, ?, 'get_status', 'queued', '{}', ?, ?)",
                (f"command-{device_id}", device_id, timestamp, timestamp),
            )
            conn.execute(
                "INSERT INTO scheduled_sms_tasks "
                "(uuid, name, device_id, receiver, next_run_at, created_at, updated_at) "
                "VALUES (?, 'keepalive', ?, '+10010', ?, ?, ?)",
                (str(uuid.uuid4()), device_id, timestamp, timestamp, timestamp),
            )
            conn.execute(
                "INSERT INTO notification_channels "
                "(uuid, name, type, config_json, events_json, device_id, created_at, updated_at) "
                "VALUES (?, 'channel', 'feishu', '{}', '[]', ?, ?, ?)",
                (str(uuid.uuid4()), device_id, timestamp, timestamp),
            )
            conn.commit()

    def test_online_backup_contains_committed_rows_still_in_wal(self) -> None:
        writer = sqlite3.connect(self.path)
        try:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            timestamp = now_shanghai()
            writer.execute(
                "INSERT INTO devices "
                "(device_id, alias, created_at, updated_at, raw_json) "
                "VALUES ('wal-device', 'committed-in-wal', ?, ?, '{}')",
                (timestamp, timestamp),
            )
            writer.commit()
            wal_path = Path(f"{self.path}-wal")
            self.assertTrue(wal_path.is_file())
            self.assertGreater(wal_path.stat().st_size, 0)

            backup = self.db.backup_database(label="wal-contract")
        finally:
            writer.close()

        _assert_healthy_sqlite(self, backup)
        with closing(sqlite3.connect(backup)) as conn, conn:
            row = conn.execute(
                "SELECT alias FROM devices WHERE device_id = 'wal-device'"
            ).fetchone()
        self.assertEqual(row, ("committed-in-wal",))

    def test_delete_device_cascades_all_owned_records_and_keeps_unrelated_data(
        self,
    ) -> None:
        self._insert_device_graph("delete-me")
        self._insert_device_graph("keep-me")
        timestamp = now_shanghai()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute(
                "INSERT INTO notification_channels "
                "(uuid, name, type, config_json, events_json, device_id, created_at, updated_at) "
                "VALUES (?, 'global', 'feishu', '{}', '[]', NULL, ?, ?)",
                (str(uuid.uuid4()), timestamp, timestamp),
            )
            conn.commit()

        self.assertTrue(self.db.delete_device("delete-me"))

        with closing(sqlite3.connect(self.path)) as conn, conn:
            for table in (
                "devices",
                "sms_messages",
                "commands",
                "scheduled_sms_tasks",
                "notification_channels",
            ):
                self.assertEqual(
                    conn.execute(
                        f'SELECT COUNT(*) FROM "{table}" WHERE device_id = ?',
                        ("delete-me",),
                    ).fetchone()[0],
                    0,
                    table,
                )
                self.assertGreater(
                    conn.execute(
                        f'SELECT COUNT(*) FROM "{table}" WHERE device_id = ?',
                        ("keep-me",),
                    ).fetchone()[0],
                    0,
                    table,
                )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM notification_channels WHERE device_id IS NULL"
                ).fetchone()[0],
                1,
            )

    def test_delete_device_rolls_back_the_whole_graph_on_failure(self) -> None:
        self._insert_device_graph("rollback-me")
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute(
                """CREATE TRIGGER reject_command_delete
                BEFORE DELETE ON commands
                WHEN OLD.device_id = 'rollback-me'
                BEGIN
                    SELECT RAISE(ABORT, 'simulated cascade failure');
                END"""
            )
            conn.commit()

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.delete_device("rollback-me")

        with closing(sqlite3.connect(self.path)) as conn, conn:
            for table in (
                "devices",
                "sms_messages",
                "commands",
                "scheduled_sms_tasks",
                "notification_channels",
            ):
                self.assertEqual(
                    conn.execute(
                        f'SELECT COUNT(*) FROM "{table}" WHERE device_id = ?',
                        ("rollback-me",),
                    ).fetchone()[0],
                    1,
                    table,
                )


class ScheduledSmsClaimContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "claim.db"
        self.db = Database(self.path)
        self.db.init()
        timestamp = now_shanghai()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute(
                "INSERT INTO devices "
                "(device_id, created_at, updated_at, raw_json) "
                "VALUES ('claim-device', ?, ?, '{}')",
                (timestamp, timestamp),
            )
            cursor = conn.execute(
                "INSERT INTO scheduled_sms_tasks "
                "(uuid, name, enabled, device_id, receiver, execution_mode, "
                "next_run_at, created_at, updated_at) "
                "VALUES (?, 'due', 1, 'claim-device', '+10010', 'backend', ?, ?, ?)",
                (
                    str(uuid.uuid4()),
                    "2000-01-01T00:00:00+08:00",
                    timestamp,
                    timestamp,
                ),
            )
            self.task_id = int(cursor.lastrowid)
            conn.execute("UPDATE scheduled_sms_tasks SET expected_iccid='claim-card' WHERE id=?", (self.task_id,))
            conn.commit()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_concurrent_manual_and_worker_claims_return_a_task_only_once(self) -> None:
        contenders = 8
        barrier = threading.Barrier(contenders)

        def claim(index: int) -> dict | None:
            barrier.wait(timeout=5)
            database = Database(self.path)
            if index % 2:
                return database.claim_scheduled_sms_task(
                    self.task_id,
                    now_iso="2026-07-21T12:00:00+08:00",
                    lease_seconds=120,
                )
            claimed = database.claim_due_scheduled_sms_tasks(
                "2026-07-21T12:00:00+08:00", limit=1, lease_seconds=120
            )
            return claimed[0] if claimed else None

        with ThreadPoolExecutor(max_workers=contenders) as executor:
            results = list(executor.map(claim, range(contenders)))

        winners = [row for row in results if row is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(winners[0]["id"], self.task_id)
        self.assertTrue(winners[0].get("claim_token"))


if __name__ == "__main__":
    unittest.main()
