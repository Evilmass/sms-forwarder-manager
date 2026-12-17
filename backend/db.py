from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import threading
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ASIA_SHANGHAI = timezone(timedelta(hours=8))


def now_shanghai() -> str:
    return datetime.now(ASIA_SHANGHAI).replace(microsecond=0).isoformat()


def epoch_seconds() -> int:
    return int(datetime.now(ASIA_SHANGHAI).timestamp())


_MOBILE_STATUS_MAP: dict[int, str] = {
    0: "未注册",
    1: "已注册",
    2: "搜网中",
    3: "注册被拒",
    4: "未知",
    5: "漫游注册",
}


def _normalize_mobile_status(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, int) or (isinstance(raw, str) and raw.strip().isdigit()):
        code = int(raw)
        return _MOBILE_STATUS_MAP.get(code, str(code))
    return str(raw).strip()


class Database:
    OFFLINE_THRESHOLD_MINUTES = 1

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._local = threading.local()

    @contextmanager
    def transaction(self):
        """Share one connection for an ingest operation and its notification outbox."""
        existing = getattr(self._local, "connection", None)
        if existing is not None:
            yield existing
            return
        with self._lock, closing(self.connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._local.connection = conn
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                self._local.connection = None

    def ping(self) -> bool:
        try:
            row = self._query_one("SELECT 1 AS ok")
            return bool(row and row["ok"] == 1)
        except sqlite3.Error:
            return False

    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        with self.transaction() as conn:
            cursor = conn.execute(sql, params)

            class Result:
                lastrowid = cursor.lastrowid
                rowcount = cursor.rowcount

            return Result()

    def _query(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        current = getattr(self._local, "connection", None)
        if current is not None:
            return [dict(row) for row in current.execute(sql, params).fetchall()]
        with self._lock, closing(self.connect()) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def _query_one(
        self, sql: str, params: tuple[Any, ...] = ()
    ) -> dict[str, Any] | None:
        rows = self._query(sql, params)
        return rows[0] if rows else None

    def list_commands(
        self,
        page_size: int = 20,
        page: int = 1,
        device_id: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        command_type: str | None = None,
        status: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        self.expire_commands()
        page, page_size = self._page_args(page, page_size)
        clauses: list[str] = []
        params: list[Any] = []
        for value, clause in (
            (device_id, "device_id = ?"),
            (start_time, "created_at >= ?"),
            (end_time, "created_at <= ?"),
            (command_type, "command = ?"),
            (status, "status = ?"),
        ):
            if value not in (None, ""):
                clauses.append(clause)
                params.append(value)
        where = " AND ".join(clauses) if clauses else "1=1"
        count = self._query_one(
            f"SELECT COUNT(*) AS cnt FROM commands WHERE {where}",
            tuple(params),
        )
        rows = self._query(
            f"SELECT * FROM commands WHERE {where} "
            "ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",
            tuple(params) + (page_size, (page - 1) * page_size),
        )
        return rows, int(count["cnt"] if count else 0)

    @staticmethod
    def _is_lwt_only_status(event: str, payload: dict[str, Any]) -> bool:
        if event != "status":
            return False
        if "raw" not in payload and "online" not in payload:
            return False
        rich_fields = {
            "device_model",
            "project",
            "version",
            "imei",
            "iccid",
            "imsi",
            "network",
            "net_type",
            "sim_id",
            "sim_slot",
            "msisdn",
            "number",
            "ip",
            "csq",
            "signal",
            "mobile_status",
            "adapter",
            "uptime",
            "mem_lua",
            "mem_sys",
            "carrier_code",
            "carrier_name",
            "rssi",
            "rsrq",
            "rsrp",
            "snr",
            "public_ip",
        }
        return not any(
            payload.get(field) is not None
            and not (
                isinstance(payload.get(field), str)
                and not str(payload.get(field)).strip()
            )
            for field in rich_fields
        )

    def record_login_attempt(
        self,
        username: str,
        client_ip: str = "",
        success: bool = False,
        reason: str | None = None,
    ) -> None:
        self._execute(
            """INSERT INTO login_attempts
            (username,client_ip,success,reason,created_at)
            VALUES (?,?,?,?,?)""",
            (
                username,
                client_ip,
                int(bool(success)),
                reason,
                now_shanghai(),
            ),
        )

    def get_device_model(self, device_id: str) -> str | None:
        row = self._query_one(
            "SELECT device_model FROM devices WHERE device_id=?",
            (device_id,),
        )
        return str(row["device_model"]) if row and row.get("device_model") else None

    # ==================== Versioned compact schema (v6) ====================

    SCHEMA_VERSION = 10
    ACTIVE_TABLES = frozenset(
        {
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
    )

    _SCHEMA_SQL = """
    CREATE TABLE devices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id TEXT NOT NULL UNIQUE,
        device_model TEXT,
        alias TEXT,
        imei TEXT,
        iccid TEXT,
        imsi TEXT,
        sim_id TEXT,
        msisdn TEXT,
        network TEXT,
        ip TEXT,
        signal INTEGER,
        online INTEGER,
        last_seen TEXT,
        project TEXT,
        version TEXT,
        mobile_status TEXT,
        adapter TEXT,
        uptime INTEGER,
        mem_lua INTEGER,
        mem_sys INTEGER,
        carrier_code TEXT,
        carrier_name TEXT,
        rssi INTEGER,
        rsrq INTEGER,
        rsrp INTEGER,
        snr INTEGER,
        public_ip TEXT,
        schedule_sync_pending INTEGER NOT NULL DEFAULT 0,
        schedule_sync_version INTEGER NOT NULL DEFAULT 0,
        schedule_ack_version INTEGER NOT NULL DEFAULT 0,
        schedule_sync_command_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        raw_json TEXT NOT NULL DEFAULT '{}',
        CHECK (online IS NULL OR online IN (0, 1))
    );
    CREATE TABLE sms_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id TEXT NOT NULL,
        message_id TEXT,
        command_id TEXT,
        direction TEXT NOT NULL,
        sender TEXT,
        receiver TEXT,
        content TEXT NOT NULL DEFAULT '',
        sim_id TEXT,
        iccid TEXT,
        imsi TEXT,
        status TEXT,
        error TEXT,
        ts INTEGER,
        created_at TEXT NOT NULL,
        raw_json TEXT NOT NULL DEFAULT '{}'
    );
    CREATE TABLE commands (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        command_id TEXT NOT NULL UNIQUE,
        device_id TEXT NOT NULL,
        command TEXT NOT NULL,
        status TEXT NOT NULL,
        payload_json TEXT NOT NULL DEFAULT '{}',
        result_json TEXT,
        error TEXT,
        published_at TEXT,
        completed_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE scheduled_sms_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uuid TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        device_id TEXT NOT NULL,
        sim_id INTEGER NOT NULL DEFAULT 0,
        receiver TEXT NOT NULL,
        content TEXT NOT NULL DEFAULT '',
        interval_days INTEGER NOT NULL DEFAULT 180,
        execution_mode TEXT NOT NULL DEFAULT 'backend',
        next_run_at TEXT NOT NULL,
        last_run_at TEXT,
        last_status TEXT,
        last_error TEXT,
        last_command_id TEXT,
        sync_pending INTEGER NOT NULL DEFAULT 0,
        claim_token TEXT,
        claimed_at TEXT,
        revision INTEGER NOT NULL DEFAULT 1,
        last_execution_id TEXT,
        last_scheduled_ts INTEGER,
        handoff_device_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK (execution_mode IN ('backend', 'device'))
    );
    CREATE TABLE notification_channels (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uuid TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        type TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 0,
        config_json TEXT NOT NULL DEFAULT '{}',
        events_json TEXT NOT NULL DEFAULT '[]',
        requires_secret_migration INTEGER NOT NULL DEFAULT 0,
        device_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE login_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        client_ip TEXT NOT NULL DEFAULT '',
        success INTEGER NOT NULL DEFAULT 0,
        reason TEXT,
        created_at TEXT NOT NULL
    );
    CREATE TABLE notification_deliveries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_key TEXT NOT NULL,
        event_type TEXT NOT NULL,
        device_id TEXT,
        channel_uuid TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_at TEXT NOT NULL,
        claim_token TEXT,
        claimed_at TEXT,
        last_error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(event_key,channel_uuid)
    );
    CREATE INDEX idx_notification_deliveries_due ON notification_deliveries(status,next_attempt_at);
    CREATE INDEX idx_devices_model_seen ON devices(device_model, last_seen DESC);
    CREATE INDEX idx_sms_device_created ON sms_messages(device_id, created_at DESC);
    CREATE UNIQUE INDEX uq_sms_message ON sms_messages(device_id, message_id)
        WHERE message_id IS NOT NULL AND message_id != '';
    CREATE INDEX idx_commands_device_created ON commands(device_id, created_at DESC);
    CREATE INDEX idx_commands_command_created ON commands(command, created_at DESC);
    CREATE INDEX idx_scheduled_sms_due
        ON scheduled_sms_tasks(enabled, execution_mode, next_run_at, claimed_at);
    CREATE INDEX idx_notification_channels_device_id
        ON notification_channels(device_id);
    """

    _V8_TASK_COLUMNS = (
        "expected_iccid TEXT",
        "last_success_at TEXT",
        "cycle_due_at TEXT",
        "deadline_at TEXT",
        "grace_days INTEGER NOT NULL DEFAULT 3",
        "max_retries INTEGER NOT NULL DEFAULT 3",
        "retry_interval_minutes INTEGER NOT NULL DEFAULT 60",
        "retry_count INTEGER NOT NULL DEFAULT 0",
        "last_attempt_no INTEGER NOT NULL DEFAULT 0",
        "paused_reason TEXT",
        "last_alert_at TEXT",
        "resolution_note TEXT",
        "resolved_at TEXT",
    )

    def _upgrade_v8(self, conn: sqlite3.Connection, *, existing: bool) -> None:
        for column in self._V8_TASK_COLUMNS:
            conn.execute(f"ALTER TABLE scheduled_sms_tasks ADD COLUMN {column}")
        conn.execute("""CREATE TABLE sim_cards (
            iccid TEXT PRIMARY KEY, alias TEXT NOT NULL DEFAULT '', phone_number TEXT,
            carrier_code TEXT, carrier_name TEXT, device_id TEXT, sim_id INTEGER,
            present INTEGER NOT NULL DEFAULT 1, observed_at TEXT, last_success_at TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        conn.execute("CREATE INDEX idx_sim_cards_device_slot ON sim_cards(device_id,sim_id)")
        conn.execute("""UPDATE scheduled_sms_tasks SET cycle_due_at=next_run_at,
            deadline_at=strftime('%Y-%m-%dT%H:%M:%S',next_run_at,'+8 hours','+3 days') || '+08:00'""")
        if existing:
            # Existing tasks have no verified card binding. Disable their device
            # copies through normal versioned synchronization until reviewed.
            conn.execute("UPDATE scheduled_sms_tasks SET paused_reason='identity_unverified',revision=revision+1")
            conn.execute("""UPDATE devices SET schedule_sync_pending=1,schedule_sync_version=schedule_sync_version+1
                WHERE device_id IN (SELECT device_id FROM scheduled_sms_tasks WHERE execution_mode='device')""")
        conn.execute("PRAGMA user_version=8")

    @staticmethod
    def _quote_identifier(value: str) -> str:
        return '"' + value.replace('"', '""') + '"'

    @staticmethod
    def _table_names(conn: sqlite3.Connection) -> set[str]:
        return {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        }

    @staticmethod
    def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
        quoted = Database._quote_identifier(table)
        return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({quoted})")}

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _create_compact_schema(self, conn: sqlite3.Connection) -> None:
        for statement in self._SCHEMA_SQL.split(";"):
            if statement.strip():
                conn.execute(statement)
        self._upgrade_v8(conn, existing=False)
        self._upgrade_v9(conn)
        self._upgrade_v10(conn)

    @staticmethod
    def _upgrade_v9(conn: sqlite3.Connection) -> None:
        conn.execute("ALTER TABLE devices ADD COLUMN reboot_schedule_json TEXT NOT NULL DEFAULT '{}'")
        conn.execute("PRAGMA user_version=9")

    # v10 只新增 MQTT 死信表，不改动已有表结构（纯增量迁移）。
    _V10_SQL = (
        """CREATE TABLE IF NOT EXISTS mqtt_dead_letters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dedupe_key TEXT NOT NULL UNIQUE,
            topic TEXT NOT NULL,
            device_id TEXT,
            payload_json TEXT NOT NULL,
            error TEXT NOT NULL DEFAULT '',
            count INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            last_seen TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS idx_mqtt_dead_letters_seen ON mqtt_dead_letters(last_seen, id)",
        "CREATE INDEX IF NOT EXISTS idx_mqtt_dead_letters_device ON mqtt_dead_letters(device_id)",
    )

    @classmethod
    def _upgrade_v10(cls, conn: sqlite3.Connection) -> None:
        for statement in cls._V10_SQL:
            conn.execute(statement)
        conn.execute("PRAGMA user_version=10")

    def _schema_is_current(self, conn: sqlite3.Connection, version: int | None = None) -> bool:
        expected_version = version or self.SCHEMA_VERSION
        expected_tables = set(self.ACTIVE_TABLES)
        if expected_version < 10:
            expected_tables.discard("mqtt_dead_letters")
        if self._table_names(conn) != expected_tables:
            return False
        if int(conn.execute("PRAGMA user_version").fetchone()[0]) != expected_version:
            return False
        required = {
            "sim_cards": {"iccid", "device_id", "sim_id", "last_success_at"},
            "devices": {
                "last_seen",
                "online",
                "schedule_sync_pending",
                "schedule_sync_version",
                "schedule_ack_version",
            },
            "sms_messages": {"sim_id", "raw_json"},
            "scheduled_sms_tasks": {
                "uuid",
                "sync_pending",
                "claim_token",
                "claimed_at",
                "revision",
                "last_execution_id",
                "expected_iccid",
                "last_success_at",
                "deadline_at",
                "paused_reason",
            },
            "notification_channels": {
                "uuid",
                "events_json",
                "requires_secret_migration",
            },
        }
        if (version or self.SCHEMA_VERSION) >= 9:
            required["devices"].add("reboot_schedule_json")
        return all(
            columns <= self._table_columns(conn, table)
            for table, columns in required.items()
        )

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, closing(self.connect()) as conn:
            if not self._table_names(conn):
                with conn:
                    self._create_compact_schema(conn)
                    conn.execute(f"PRAGMA user_version={self.SCHEMA_VERSION}")
            elif int(conn.execute("PRAGMA user_version").fetchone()[0]) == 6:
                if self._table_names(conn) != set(self.ACTIVE_TABLES) - {
                    "notification_deliveries", "sim_cards", "mqtt_dead_letters"
                }:
                    raise RuntimeError(
                        "schema v6 tables do not match; preserve the database for inspection"
                    )
                self.backup_database("before-v7")
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    additions = {
                        "devices": (
                            "schedule_sync_version INTEGER NOT NULL DEFAULT 0",
                            "schedule_ack_version INTEGER NOT NULL DEFAULT 0",
                            "schedule_sync_command_id TEXT",
                        ),
                        "scheduled_sms_tasks": (
                            "revision INTEGER NOT NULL DEFAULT 1",
                            "last_execution_id TEXT",
                            "last_scheduled_ts INTEGER",
                            "handoff_device_id TEXT",
                        ),
                    }
                    for table, columns in additions.items():
                        for column in columns:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
                    for statement in self._SCHEMA_SQL.split(";"):
                        if statement.strip().startswith(
                            (
                                "CREATE TABLE notification_deliveries",
                                "CREATE INDEX idx_notification_deliveries",
                            )
                        ):
                            conn.execute(statement)
                    conn.execute(
                        "UPDATE devices SET schedule_sync_pending=1 WHERE device_id IN (SELECT device_id FROM scheduled_sms_tasks WHERE execution_mode='device')"
                    )
                    conn.execute("PRAGMA user_version=7")
            elif int(conn.execute("PRAGMA user_version").fetchone()[0]) not in (7, 8, 9) and not self._schema_is_current(conn):
                raise RuntimeError(
                    f"unsupported database schema: {self.path}; only v6/v7/v8/v9 to v10 is supported; "
                    "preserve the database and restore a compatible backup"
                )
            if int(conn.execute("PRAGMA user_version").fetchone()[0]) == 7:
                if self._table_names(conn) != set(self.ACTIVE_TABLES) - {"sim_cards", "mqtt_dead_letters"}:
                    raise RuntimeError("schema v7 tables do not match; preserve the database for inspection")
                self.backup_database("before-v8")
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    self._upgrade_v8(conn, existing=True)
            if int(conn.execute("PRAGMA user_version").fetchone()[0]) == 8:
                if not self._schema_is_current(conn, version=8):
                    raise RuntimeError("schema v8 tables do not match; preserve the database for inspection")
                self.backup_database("before-v9")
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    self._upgrade_v9(conn)
            if int(conn.execute("PRAGMA user_version").fetchone()[0]) == 9:
                if not self._schema_is_current(conn, version=9):
                    raise RuntimeError("schema v9 tables do not match; preserve the database for inspection")
                self.backup_database("before-v10")
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    self._upgrade_v10(conn)
            conn.execute("PRAGMA journal_mode=WAL")
            check = conn.execute("PRAGMA quick_check").fetchone()
            if not check or check[0] != "ok":
                raise RuntimeError("database quick_check failed after initialization")

    @staticmethod
    def _strip_command_secrets(value: Any) -> Any:
        blocked = {
            "auth",
            "authorization",
            "command_token",
            "token",
            "access_token",
            "password",
            "secret",
            "api_key",
        }
        if isinstance(value, dict):
            return {
                str(key): Database._strip_command_secrets(child)
                for key, child in value.items()
                if str(key).lower() not in blocked
            }
        if isinstance(value, list):
            return [Database._strip_command_secrets(child) for child in value]
        return value

    @staticmethod
    def _json_object(value: Any) -> dict[str, Any]:
        if isinstance(value, dict):
            return dict(value)
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                return dict(parsed) if isinstance(parsed, dict) else {}
            except (TypeError, ValueError):
                return {}
        return {}

    def backup_database(self, label: str = "backup") -> Path:
        if not self.path.exists():
            raise FileNotFoundError(self.path)
        timestamp = datetime.now(ASIA_SHANGHAI).strftime("%Y%m%d-%H%M%S-%f%z")
        backup_path = self.path.with_name(
            f"{self.path.stem}.{label}-{timestamp}{self.path.suffix or '.db'}"
        )
        with self._lock, closing(self.connect()) as source:
            source.execute("BEGIN")
            try:
                source_counts = {
                    table: int(
                        source.execute(
                            f"SELECT COUNT(*) FROM {self._quote_identifier(table)}"
                        ).fetchone()[0]
                    )
                    for table in self._table_names(source)
                }
                with closing(sqlite3.connect(backup_path)) as target:
                    source.backup(target)
                    target.commit()
            finally:
                source.execute("ROLLBACK")
        with closing(sqlite3.connect(backup_path)) as check_conn:
            quick_check = check_conn.execute("PRAGMA quick_check").fetchone()
            if not quick_check or quick_check[0] != "ok":
                backup_path.unlink(missing_ok=True)
                raise RuntimeError("backup quick_check failed")
            for table, expected in source_counts.items():
                actual = int(
                    check_conn.execute(
                        f"SELECT COUNT(*) FROM {self._quote_identifier(table)}"
                    ).fetchone()[0]
                )
                if actual != expected:
                    backup_path.unlink(missing_ok=True)
                    raise RuntimeError(f"backup verification failed for table {table}")
        return backup_path

    # ==================== Compact-schema device/event operations ====================

    @staticmethod
    def _page_args(page: int, page_size: int, maximum: int = 500) -> tuple[int, int]:
        safe_page = max(1, int(page or 1))
        safe_size = min(maximum, max(1, int(page_size or 20)))
        return safe_page, safe_size

    def get_device(self, device_id: str) -> dict[str, Any] | None:
        row = self._query_one("SELECT * FROM devices WHERE device_id = ?", (device_id,))
        if row:
            row["is_online"] = self._device_row_online(row)
        return row

    def _device_row_online(self, row: dict[str, Any]) -> bool:
        if row.get("online") == 0:
            return False
        last_seen = row.get("last_seen")
        if not last_seen:
            return False
        threshold = (
            datetime.now(ASIA_SHANGHAI)
            - timedelta(minutes=self.OFFLINE_THRESHOLD_MINUTES)
        ).isoformat()
        return str(last_seen) >= threshold

    def list_devices(
        self,
        page_size: int = 20,
        page: int = 1,
        status: str | None = None,
        lightweight: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        page, page_size = self._page_args(page, page_size)
        threshold = (
            datetime.now(ASIA_SHANGHAI)
            - timedelta(minutes=self.OFFLINE_THRESHOLD_MINUTES)
        ).isoformat()
        online = "(COALESCE(online,1)!=0 AND COALESCE(last_seen,'')>=?)"
        where, params = "1=1", []
        if status in {"online", "offline"}:
            where = online if status == "online" else f"NOT {online}"
            params.append(threshold)
        columns = (
            "device_id,device_model,alias,sim_id,msisdn,carrier_name,signal,mobile_status,online,last_seen,"
            "CASE WHEN json_valid(raw_json) THEN json_object('sim_priority_protocol',json_extract(raw_json,'$.sim_priority_protocol'),"
            "'sim_priority',json_extract(raw_json,'$.sim_priority')) ELSE '{}' END AS capabilities_json"
            if lightweight
            else "*"
        )
        total = self._query_one(
            f"SELECT COUNT(*) AS count FROM devices WHERE {where}", tuple(params)
        )["count"]
        rows = self._query(
            f"SELECT {columns} FROM devices WHERE {where} ORDER BY last_seen DESC,id DESC LIMIT ? OFFSET ?",
            (*params, page_size, (page - 1) * page_size),
        )
        for row in rows:
            row["is_online"] = self._device_row_online(row)
        return rows, total

    def dashboard_summary(self) -> dict[str, Any]:
        devices, device_total = self.list_devices(page_size=20, page=1)
        recent_sms, sms_total = self.list_sms(page_size=10, page=1)
        _commands, command_total = self.list_commands(page_size=1, page=1)
        return {
            "stats": {
                "devices": device_total,
                "sms": sms_total,
                "commands": command_total,
            },
            "devices": devices,
            "recent_sms": recent_sms,
        }

    def sms_updates(self, after_id: int | None = None) -> dict[str, int]:
        # 按入库 ID 检测收件，补传的旧时间短信也能提醒；单条查询保证数量与游标一致。
        if after_id is None:
            row = self._query_one("SELECT COALESCE(MAX(id), 0) AS latest_id FROM sms_messages")
            return {"latest_id": int(row["latest_id"]), "new_count": 0}
        row = self._query_one(
            "SELECT COUNT(*) AS new_count, COALESCE(MAX(id), ?) AS latest_id "
            "FROM sms_messages WHERE direction = 'inbound' AND id > ?",
            (after_id, after_id),
        )
        return {"latest_id": int(row["latest_id"]), "new_count": int(row["new_count"])}

    def list_sms(
        self,
        page_size: int = 20,
        page: int = 1,
        device_id: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        phone: str | None = None,
        carrier: str | None = None,
        status: str | None = None,
        content_search: str | None = None,
        direction: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        page, page_size = self._page_args(page, page_size, maximum=10000)
        where, params, join = self._sms_filter_sql(
            {
                "device_id": device_id,
                "start_time": start_time,
                "end_time": end_time,
                "phone": phone,
                "carrier": carrier,
                "status": status,
                "content_search": content_search,
                "direction": direction,
            }
        )
        count = self._query_one(
            f"SELECT COUNT(*) AS cnt FROM sms_messages s {join} WHERE {where}",
            tuple(params),
        )
        rows = self._query(
            f"SELECT s.*, (SELECT group_concat(status) FROM notification_deliveries WHERE event_key='sms_received:'||s.device_id||':'||s.id) AS notification_states FROM sms_messages s {join} WHERE {where} "
            "ORDER BY s.created_at DESC, s.id DESC LIMIT ? OFFSET ?",
            tuple(params) + (page_size, (page - 1) * page_size),
        )
        for row in rows:
            raw = self._json_object(row["raw_json"])
            states = set(filter(None, (row.pop("notification_states") or "").split(",")))
            row["notification_status"] = self._sms_notification_status(raw, states) if row["direction"] == "inbound" and raw.get("receipt_protocol") == 1 else None
        return rows, int(count["cnt"] if count else 0)

    def _sms_filter_sql(self, filters: dict[str, Any]) -> tuple[str, list[Any], str]:
        clauses: list[str] = []
        params: list[Any] = []
        join = ""
        if filters.get("device_id"):
            clauses.append("s.device_id = ?")
            params.append(filters["device_id"])
        if filters.get("start_time"):
            clauses.append("s.created_at >= ?")
            params.append(filters["start_time"])
        if filters.get("end_time"):
            clauses.append("s.created_at <= ?")
            params.append(filters["end_time"])
        if filters.get("phone"):
            clauses.append("(s.sender LIKE ? OR s.receiver LIKE ?)")
            pattern = f"%{filters['phone']}%"
            params.extend((pattern, pattern))
        if filters.get("status"):
            clauses.append("s.status = ?")
            params.append(filters["status"])
        if filters.get("direction"):
            clauses.append("s.direction = ?")
            params.append(filters["direction"])
        content_search = filters.get("content_search") or filters.get("content")
        if content_search:
            clauses.append("s.content LIKE ?")
            params.append(f"%{content_search}%")
        if filters.get("carrier"):
            join = "LEFT JOIN devices d ON d.device_id = s.device_id"
            clauses.append("(d.carrier_name LIKE ? OR d.carrier_code LIKE ?)")
            pattern = f"%{filters['carrier']}%"
            params.extend((pattern, pattern))
        return " AND ".join(clauses) if clauses else "1=1", params, join

    def upsert_device(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        device_id = payload.get("device_id")
        if not device_id:
            return None
        now = now_shanghai()
        field_sources: dict[str, tuple[str, ...]] = {
            "device_model": ("device_model",),
            "imei": ("imei",),
            "iccid": ("iccid",),
            "imsi": ("imsi",),
            "sim_id": ("sim_id", "sim_slot"),
            "msisdn": ("msisdn", "number"),
            "network": ("network", "net_type"),
            "ip": ("ip",),
            "signal": ("signal", "csq"),
            "project": ("project",),
            "version": ("version",),
            "mobile_status": ("mobile_status",),
            "adapter": ("adapter",),
            "uptime": ("uptime",),
            "mem_lua": ("mem_lua",),
            "mem_sys": ("mem_sys",),
            "carrier_code": ("carrier_code",),
            "carrier_name": ("carrier_name",),
            "rssi": ("rssi",),
            "rsrq": ("rsrq",),
            "rsrp": ("rsrp",),
            "snr": ("snr",),
            "public_ip": ("public_ip",),
        }
        updates: dict[str, Any] = {}
        for column, sources in field_sources.items():
            for source in sources:
                if source in payload and payload[source] is not None:
                    value = payload[source]
                    if isinstance(value, str) and not value.strip():
                        continue
                    if column in {"sim_id", "adapter"}:
                        value = str(value)
                    elif column == "mobile_status":
                        value = _normalize_mobile_status(value)
                    updates[column] = value
                    break
        safe_payload = self._strip_command_secrets(payload)
        reported_online = payload.get("online")
        if reported_online is None:
            online = 1
        elif isinstance(reported_online, str):
            online = int(
                reported_online.strip().lower()
                not in {"", "0", "false", "offline", "no"}
            )
        else:
            online = int(bool(reported_online))
        if str(payload.get("status") or "").strip().lower() == "offline":
            online = 0
        with self.transaction() as conn:
            current = conn.execute(
                "SELECT raw_json,device_model FROM devices WHERE device_id = ?",
                (str(device_id),),
            ).fetchone()
            if (
                current
                and current["device_model"]
                and updates.get("device_model")
                and current["device_model"] != updates["device_model"]
            ):
                raise ValueError(
                    f"device_id {device_id} already belongs to model {current['device_model']}"
                )
            raw = self._json_object(current["raw_json"] if current else None)
            if payload.get("event") == "boot":
                for key in ("sim_identity_protocol", "schedule_result_protocol", "sim_priority_protocol", "sms_receipt_protocol", "sim_priority", "reboot_schedule_protocol", "reboot_schedule"):
                    raw.pop(key, None)
            raw.update(safe_payload)
            conn.execute(
                """INSERT INTO devices
                (device_id,online,last_seen,created_at,updated_at,raw_json)
                VALUES (?,?,?,?,?,?)
                ON CONFLICT(device_id) DO UPDATE SET
                    online=excluded.online,last_seen=excluded.last_seen,
                    updated_at=excluded.updated_at,
                    raw_json=excluded.raw_json""",
                (
                    str(device_id),
                    online,
                    now,
                    now,
                    now,
                    json.dumps(raw, ensure_ascii=False),
                ),
            )
            if updates:
                assignments = ", ".join(f"{column} = ?" for column in updates)
                conn.execute(
                    f"UPDATE devices SET {assignments} WHERE device_id = ?",
                    tuple(updates.values()) + (str(device_id),),
                )
            if payload.get("event") == "sim_removed":
                conn.execute(
                    """UPDATE devices SET sim_id=NULL,msisdn=NULL,iccid=NULL,imsi=NULL,
                    carrier_code=NULL,carrier_name=NULL,mobile_status=NULL
                    WHERE device_id=?""",
                    (str(device_id),),
                )
        return self.get_device(str(device_id))

    def touch_device(self, device_id: str) -> None:
        if not device_id:
            return
        now = now_shanghai()
        self._execute(
            """INSERT INTO devices
            (device_id,online,last_seen,created_at,updated_at,raw_json)
            VALUES (?,1,?,?,?,'{}')
            ON CONFLICT(device_id) DO UPDATE SET
                online=1,last_seen=excluded.last_seen,updated_at=excluded.updated_at""",
            (device_id, now, now, now),
        )

    def set_device_online(
        self, device_id: str, online: bool, touch: bool = False
    ) -> bool:
        if not device_id:
            return False
        now = now_shanghai()
        with self.transaction() as conn:
            current = conn.execute(
                "SELECT online FROM devices WHERE device_id=?", (device_id,)
            ).fetchone()
            if current is None:
                conn.execute(
                    """INSERT INTO devices
                    (device_id,online,last_seen,created_at,updated_at,raw_json)
                    VALUES (?,?,?,?,?,'{}')""",
                    (device_id, int(online), now if touch else None, now, now),
                )
                return True
            changed = current["online"] != int(online)
            if touch:
                conn.execute(
                    "UPDATE devices SET online=?,last_seen=?,updated_at=? WHERE device_id=?",
                    (int(online), now, now, device_id),
                )
            else:
                conn.execute(
                    "UPDATE devices SET online=?,updated_at=? WHERE device_id=?",
                    (int(online), now, device_id),
                )
            return changed

    def insert_sms(self, payload: dict[str, Any]) -> bool:
        device_id = str(payload.get("device_id") or "")
        if not device_id:
            return False
        message_id = payload.get("message_id")
        command_id = payload.get("command_id")
        now = now_shanghai()
        safe = self._strip_command_secrets(payload)
        with self.transaction() as conn:
            existing = None
            if message_id:
                existing = conn.execute(
                    "SELECT * FROM sms_messages WHERE device_id=? AND message_id=?",
                    (device_id, str(message_id)),
                ).fetchone()
            elif command_id:
                existing = conn.execute(
                    "SELECT * FROM sms_messages WHERE device_id=? AND command_id=? ORDER BY id DESC LIMIT 1",
                    (device_id, str(command_id)),
                ).fetchone()
            if existing:
                payload["_sms_row_id"] = existing["id"]
                changed = any(
                    payload.get(key) is not None and payload.get(key) != existing[key]
                    for key in ("status", "error", "content", "sender", "receiver")
                )
                if changed:
                    previous_raw = self._json_object(existing["raw_json"])
                    if previous_raw.get("fallback_state") == "sent":
                        safe["fallback_state"] = "sent"
                    conn.execute(
                        """UPDATE sms_messages SET status=COALESCE(?,status),
                        error=COALESCE(?,error),content=COALESCE(?,content),raw_json=?
                        WHERE id=?""",
                        (
                            payload.get("status"),
                            payload.get("error"),
                            payload.get("content"),
                            json.dumps(safe, ensure_ascii=False),
                            existing["id"],
                        ),
                    )
                return changed
            inserted = conn.execute(
                """INSERT INTO sms_messages
                (device_id,message_id,command_id,direction,sender,receiver,content,
                 sim_id,iccid,imsi,status,error,ts,created_at,raw_json)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    device_id,
                    str(message_id) if message_id is not None else None,
                    str(command_id) if command_id is not None else None,
                    payload.get("direction")
                    or (
                        "outbound" if payload.get("event") == "sms_sent" else "inbound"
                    ),
                    payload.get("sender"),
                    payload.get("receiver"),
                    payload.get("content") or "",
                    str(payload.get("sim_id"))
                    if payload.get("sim_id") is not None
                    else None,
                    payload.get("iccid"),
                    payload.get("imsi"),
                    payload.get("status"),
                    payload.get("error"),
                    payload.get("ts"),
                    now,
                    json.dumps(safe, ensure_ascii=False),
                ),
            )
            payload["_sms_row_id"] = inserted.lastrowid
            return True

    def record_mqtt_payload(self, topic: str, payload: dict[str, Any]) -> bool:
        event = str(payload.get("event") or topic.rsplit("/", 1)[-1])
        parts = topic.split("/")
        device_id = payload.get("device_id") or (parts[1] if len(parts) >= 2 else None)
        if device_id:
            payload["device_id"] = str(device_id)
        if parts and parts[0]:
            payload["device_model"] = "air8000" if parts[0] == "Air8000" else parts[0]
        existing_model = self.get_device_model(str(device_id or ""))
        if (
            existing_model
            and payload.get("device_model")
            and existing_model != payload["device_model"]
        ):
            raise ValueError(
                f"device_id {device_id} already belongs to model {existing_model}"
            )
        if event == "status" and self._is_lwt_only_status(event, payload):
            online = (
                bool(payload.get("online"))
                and str(payload.get("status", "")).lower() != "offline"
            )
            return self.set_device_online(str(device_id or ""), online, touch=online)
        if not device_id:
            return False
        if event == "device_error":
            self.upsert_device(
                {
                    "device_id": str(device_id),
                    "device_model": payload.get("device_model"),
                }
            )
            return True
        if event in {
            "status",
            "boot",
            "device_info",
            "firmware_version",
            "sim_ready",
            "sim_changed",
            "sim_removed",
            "sim_number_updated",
        }:
            payload["event"] = event
            self.upsert_device(payload)
            self.observe_sim_cards(payload)
            return True
        self.touch_device(str(device_id))
        self._execute(
            "UPDATE devices SET device_model=COALESCE(device_model,?) WHERE device_id=?",
            (payload.get("device_model"), str(device_id)),
        )
        if event in {"sms_received", "sms_sent"}:
            inserted = self.insert_sms(payload)
            if event == "sms_sent":
                self.update_scheduled_sms_result(payload)
            return inserted
        if event == "command_result":
            changed = self.update_command_result(payload)
            self.update_scheduled_sms_result(payload)
            return changed
        if event == "scheduled_sms_result":
            return self.update_scheduled_sms_result(payload)
        return True

    def observe_sim_cards(self, payload: dict[str, Any]) -> None:
        """Track physical cards independently; cached inactive slots never steal a card."""
        device_id = str(payload.get("device_id") or "")
        if not device_id:
            return
        now = now_shanghai()
        slot_samples = payload.get("sim_slots")
        samples = [dict(item) for item in slot_samples if isinstance(item, dict)] if isinstance(slot_samples, list) else []
        if payload.get("sim_id") in (0, 1, "0", "1"):
            samples.append({**payload, "active": True, "present": payload.get("event") != "sim_removed"})
        affected = set()
        with self.transaction() as conn:
            for sample in samples:
                if sample.get("sim_id") not in (0, 1, "0", "1"):
                    continue
                slot = int(sample["sim_id"])
                iccid = str(sample.get("iccid") or "").strip()
                if sample.get("present") is False:
                    conn.execute("UPDATE sim_cards SET present=0,updated_at=? WHERE device_id=? AND sim_id=?", (now, device_id, slot))
                    conflicts = conn.execute("SELECT id,execution_mode FROM scheduled_sms_tasks WHERE device_id=? AND sim_id=? AND paused_reason IS NULL", (device_id, slot)).fetchall()
                    for task in conflicts:
                        conn.execute("UPDATE scheduled_sms_tasks SET paused_reason='card_changed',revision=revision+1,updated_at=? WHERE id=?", (now, task["id"]))
                        if task["execution_mode"] == "device":
                            affected.add(device_id)
                    continue
                if not iccid or len(iccid) > 64:
                    continue
                previous = conn.execute("SELECT * FROM sim_cards WHERE iccid=?", (iccid,)).fetchone()
                if previous and not sample.get("active"):
                    # An offline SIM snapshot is historical, not a new location observation.
                    continue
                try:
                    observed_at = datetime.fromtimestamp(int(sample["observed_ts"]), ASIA_SHANGHAI).isoformat() if sample.get("observed_ts") else now
                except (ValueError, TypeError, OverflowError, OSError):
                    observed_at = now
                conn.execute("UPDATE sim_cards SET present=0,updated_at=? WHERE device_id=? AND sim_id=? AND iccid<>?", (now, device_id, slot, iccid))
                conn.execute("""INSERT INTO sim_cards
                    (iccid,phone_number,carrier_code,carrier_name,device_id,sim_id,present,observed_at,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,1,?,?,?) ON CONFLICT(iccid) DO UPDATE SET
                    phone_number=COALESCE(NULLIF(sim_cards.phone_number,''),excluded.phone_number),
                    carrier_code=COALESCE(excluded.carrier_code,sim_cards.carrier_code),
                    carrier_name=COALESCE(excluded.carrier_name,sim_cards.carrier_name),
                    device_id=excluded.device_id,sim_id=excluded.sim_id,present=1,
                    observed_at=excluded.observed_at,updated_at=excluded.updated_at""",
                    (iccid, sample.get("msisdn"), sample.get("carrier_code"), sample.get("carrier_name"), device_id, slot, observed_at, now, now))
                conflicts = conn.execute("""SELECT id,device_id,execution_mode FROM scheduled_sms_tasks
                    WHERE expected_iccid IS NOT NULL AND paused_reason IS NULL AND
                    ((device_id=? AND sim_id=? AND expected_iccid<>?) OR
                     (expected_iccid=? AND (device_id<>? OR sim_id<>?)))""",
                    (device_id, slot, iccid, iccid, device_id, slot)).fetchall()
                for task in conflicts:
                    conn.execute("UPDATE scheduled_sms_tasks SET paused_reason='card_changed',revision=revision+1,updated_at=? WHERE id=?", (now, task["id"]))
                    if task["execution_mode"] == "device":
                        affected.add(task["device_id"])
            for affected_device in affected:
                self.bump_device_schedule_version(affected_device)

    def list_sim_cards(self, device_id: str | None = None, page: int = 1, page_size: int = 20) -> tuple[list[dict[str, Any]], int]:
        page, page_size = self._page_args(page, page_size)
        where, params = ("device_id=?", (device_id,)) if device_id else ("1=1", ())
        count = self._query_one(f"SELECT COUNT(*) AS count FROM sim_cards WHERE {where}", params)
        rows = self._query(f"SELECT * FROM sim_cards WHERE {where} ORDER BY observed_at DESC,iccid LIMIT ? OFFSET ?", params + (page_size, (page - 1) * page_size))
        return rows, int(count["count"])

    def get_sim_card(self, iccid: str) -> dict[str, Any] | None:
        return self._query_one("SELECT * FROM sim_cards WHERE iccid=?", (iccid,))

    def update_sim_card(self, iccid: str, alias: str | None, phone_number: str | None) -> dict[str, Any] | None:
        self._execute("UPDATE sim_cards SET alias=COALESCE(?,alias),phone_number=COALESCE(?,phone_number),updated_at=? WHERE iccid=?", (alias, phone_number, now_shanghai(), iccid))
        return self.get_sim_card(iccid)

    def update_device(
        self, device_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        if "alias" not in updates:
            return None
        cur = self._execute(
            "UPDATE devices SET alias=?,updated_at=? WHERE device_id=?",
            (updates.get("alias"), now_shanghai(), device_id),
        )
        return self.get_device(device_id) if cur.rowcount else None

    def delete_device(self, device_id: str) -> bool:
        if not device_id:
            return False
        with self.transaction() as conn:
            exists = conn.execute(
                "SELECT 1 FROM devices WHERE device_id=?", (device_id,)
            ).fetchone()
            if not exists:
                return False
            for table in (
                "sms_messages",
                "commands",
                "scheduled_sms_tasks",
                "notification_channels",
                "notification_deliveries",
                "mqtt_dead_letters",
            ):
                conn.execute(f"DELETE FROM {table} WHERE device_id=?", (device_id,))
            conn.execute("DELETE FROM devices WHERE device_id=?", (device_id,))
            conn.execute("UPDATE sim_cards SET device_id=NULL,sim_id=NULL,present=0,updated_at=? WHERE device_id=?", (now_shanghai(), device_id))
        return True

    # ==================== Compact-schema commands and notifications ====================

    def get_command(self, command_id: str) -> dict[str, Any] | None:
        self.expire_commands()
        return self._query_one(
            "SELECT * FROM commands WHERE command_id=?", (command_id,)
        )

    def expire_commands(self) -> None:
        cutoff = self._claim_cutoff(now_shanghai(), 120)
        with self.transaction() as conn:
            conn.execute(
                """UPDATE commands SET status='unknown',error='device result not received',updated_at=?
                         WHERE status IN ('queued','published','processing') AND created_at<?""",
                (now_shanghai(), cutoff),
            )
            conn.execute("""UPDATE scheduled_sms_tasks SET last_status='unknown',last_error='device result not received',paused_reason='unknown'
                         WHERE last_status IN ('queued','published','processing') AND last_command_id IN
                         (SELECT command_id FROM commands WHERE status='unknown')""")

    def create_command(
        self, device_id: str, command_id: str, command: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        now = now_shanghai()
        safe_payload = self._strip_command_secrets(payload)
        self._execute(
            """INSERT INTO commands
            (command_id,device_id,command,status,payload_json,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?)""",
            (
                command_id,
                device_id,
                command,
                "queued",
                json.dumps(safe_payload, ensure_ascii=False),
                now,
                now,
            ),
        )
        return self.get_command(command_id) or {}

    def mark_command_published(
        self, command_id: str, ok: bool, error: str | None = None
    ) -> None:
        now = now_shanghai()
        self._execute(
            """UPDATE commands SET
            status=CASE WHEN status IN ('succeeded','failed','unknown','processing') THEN status ELSE ? END,
            error=CASE WHEN status IN ('succeeded','failed','unknown','processing') THEN error ELSE ? END,
            published_at=COALESCE(published_at,?),updated_at=?
            WHERE command_id=?""",
            (
                "published" if ok else "publish_failed",
                error,
                now if ok else None,
                now,
                command_id,
            ),
        )

    def update_command_result(self, payload: dict[str, Any]) -> bool:
        command_id = payload.get("command_id")
        if not command_id:
            return False
        safe_result = self._strip_command_secrets(payload)
        result_json = json.dumps(safe_result, ensure_ascii=False, sort_keys=True)
        status = self.result_status(payload)
        now = now_shanghai()
        with self.transaction() as conn:
            current = conn.execute(
                "SELECT * FROM commands WHERE command_id=?", (str(command_id),)
            ).fetchone()
            if not current:
                return False
            if (
                current["status"] in {"succeeded", "failed"}
                and status != current["status"]
            ):
                return False
            reported_device = str(payload.get("device_id") or "")
            if reported_device and reported_device != str(current["device_id"]):
                return False
            changed = not (
                current["status"] == status
                and (current["result_json"] or "") == result_json
                and current["error"] == payload.get("error")
            )
            if changed:
                conn.execute(
                    """UPDATE commands SET status=?,result_json=?,error=?,
                    completed_at=?,updated_at=? WHERE command_id=?""",
                    (
                        status,
                        result_json,
                        payload.get("error"),
                        now,
                        now,
                        str(command_id),
                    ),
                )
            return changed

    @staticmethod
    def result_status(payload: dict[str, Any]) -> str:
        outcome = payload.get("result_status") or payload.get("status")
        if outcome in {"unknown", "processing"}:
            return str(outcome)
        return (
            "succeeded"
            if payload.get("success") is True or outcome == "sent"
            else "failed"
        )

    @staticmethod
    def _notification_events_json(events: Any) -> str:
        if events is None:
            return "[]"
        if not isinstance(events, list) or not all(
            isinstance(event, str) and event.strip() for event in events
        ):
            raise ValueError("notification events must be a list of non-empty strings")
        normalized = list(dict.fromkeys(event.strip() for event in events))
        allowed = {
            "sms_received",
            "sms_sent",
            "device_error",
            "device_offline",
            "device_online",
            "scheduled_sms_failed",
        }
        unsupported = sorted(set(normalized) - allowed)
        if unsupported:
            raise ValueError(
                "unsupported notification events: " + ", ".join(unsupported)
            )
        return json.dumps(normalized, ensure_ascii=False)

    def list_notification_channels(self) -> list[dict[str, Any]]:
        return self._query("SELECT * FROM notification_channels ORDER BY id DESC")

    def list_notification_channels_for_device(
        self, device_id: str
    ) -> list[dict[str, Any]]:
        from .notifications import resolve_notification_config

        global_rows = self._query(
            """SELECT * FROM notification_channels
            WHERE enabled=1 AND device_id IS NULL ORDER BY id DESC"""
        )
        device_rows = self._query(
            """SELECT * FROM notification_channels
            WHERE enabled=1 AND device_id=? ORDER BY id DESC""",
            (device_id,),
        )
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for row in global_rows + device_rows:
            type_ = str(row.get("type") or "")
            config = self._json_object(row.get("config_json"))
            try:
                comparable = resolve_notification_config(type_, config)
                fingerprint = json.dumps(
                    comparable,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
            except ValueError:
                fingerprint = str(row.get("config_json") or "{}")
            merged[(type_, fingerprint)] = row
        return list(merged.values())

    def list_global_notification_channels(self) -> list[dict[str, Any]]:
        return self._query(
            """SELECT * FROM notification_channels
            WHERE enabled=1 AND device_id IS NULL ORDER BY id DESC"""
        )

    def get_notification_channel(self, channel_id: int) -> dict[str, Any] | None:
        return self._query_one(
            "SELECT * FROM notification_channels WHERE id=?", (int(channel_id),)
        )

    def create_notification_channel(
        self,
        name: str,
        type_: str,
        enabled: bool,
        config: dict[str, Any],
        device_id: str | None = None,
        events: list[str] | None = None,
        uuid_: str | None = None,
    ) -> dict[str, Any]:
        from .notifications import prepare_notification_config

        safe_config = prepare_notification_config(type_, config, enabled=bool(enabled))
        now = now_shanghai()
        cur = self._execute(
            """INSERT INTO notification_channels
            (uuid,name,type,enabled,config_json,events_json,device_id,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                uuid_ or str(uuid.uuid4()),
                name,
                type_,
                int(bool(enabled)),
                json.dumps(safe_config, ensure_ascii=False),
                self._notification_events_json(events),
                device_id or None,
                now,
                now,
            ),
        )
        return self.get_notification_channel(int(cur.lastrowid)) or {}

    def update_notification_channel(
        self, channel_id: int, patch: dict[str, Any]
    ) -> dict[str, Any] | None:
        from .notifications import prepare_notification_config

        current = self.get_notification_channel(channel_id)
        if not current:
            return None
        type_ = str(patch.get("type", current["type"]))
        enabled = bool(patch.get("enabled", bool(current["enabled"])))
        if "config" in patch:
            if not isinstance(patch["config"], dict):
                raise ValueError("notification config must be an object")
            config = dict(patch["config"])
        else:
            config = self._json_object(current.get("config_json"))
        safe_config = prepare_notification_config(type_, config, enabled=enabled)
        events_json = (
            self._notification_events_json(patch["events"])
            if "events" in patch
            else str(current.get("events_json") or "[]")
        )
        self._execute(
            """UPDATE notification_channels SET name=?,type=?,enabled=?,config_json=?,
            events_json=?,device_id=?,updated_at=? WHERE id=?""",
            (
                patch.get("name", current["name"]),
                type_,
                int(enabled),
                json.dumps(safe_config, ensure_ascii=False),
                events_json,
                (patch["device_id"] or None)
                if "device_id" in patch
                else current.get("device_id"),
                now_shanghai(),
                int(channel_id),
            ),
        )
        return self.get_notification_channel(channel_id)

    def delete_notification_channel(self, channel_id: int) -> bool:
        return (
            self._execute(
                "DELETE FROM notification_channels WHERE id=?", (int(channel_id),)
            ).rowcount
            > 0
        )

    # ==================== Compact-schema scheduled SMS ====================

    @staticmethod
    def _normalize_scheduled_sms_task(row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["enabled"] = bool(item.get("enabled"))
        item["sync_pending"] = bool(item.get("sync_pending"))
        item["sim_id"] = int(item.get("sim_id") or 0)
        item["interval_days"] = int(item.get("interval_days") or 180)
        return item

    def list_scheduled_sms_tasks(
        self,
        page_size: int = 20,
        page: int = 1,
        device_id: str | None = None,
        execution_mode: str | None = None,
        enabled: bool | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        page, page_size = self._page_args(page, page_size)
        clauses: list[str] = []
        params: list[Any] = []
        if device_id:
            clauses.append("device_id=?")
            params.append(device_id)
        if execution_mode:
            clauses.append("execution_mode=?")
            params.append(execution_mode)
        if enabled is not None:
            clauses.append("enabled=?")
            params.append(int(bool(enabled)))
        where = " AND ".join(clauses) if clauses else "1=1"
        count = self._query_one(
            f"SELECT COUNT(*) AS cnt FROM scheduled_sms_tasks WHERE {where}",
            tuple(params),
        )
        rows = self._query(
            f"""SELECT * FROM scheduled_sms_tasks WHERE {where}
            ORDER BY enabled DESC,next_run_at ASC,id DESC LIMIT ? OFFSET ?""",
            tuple(params) + (page_size, (page - 1) * page_size),
        )
        return [self._normalize_scheduled_sms_task(row) for row in rows], int(
            count["cnt"] if count else 0
        )

    def list_device_scheduled_sms_tasks(self, device_id: str) -> list[dict[str, Any]]:
        rows = self._query(
            """SELECT * FROM scheduled_sms_tasks
            WHERE device_id=? AND execution_mode='device' AND enabled=1
                AND handoff_device_id IS NULL AND paused_reason IS NULL AND expected_iccid IS NOT NULL
            ORDER BY next_run_at ASC,id ASC""",
            (device_id,),
        )
        return [self._normalize_scheduled_sms_task(row) for row in rows]

    def get_scheduled_sms_task(self, task_id: int) -> dict[str, Any] | None:
        row = self._query_one(
            "SELECT * FROM scheduled_sms_tasks WHERE id=?", (int(task_id),)
        )
        return self._normalize_scheduled_sms_task(row) if row else None

    def create_scheduled_sms_task(self, data: dict[str, Any]) -> dict[str, Any]:
        with self.transaction():
            mode = str(data.get("execution_mode") or "backend")
            if mode not in {"backend", "device"}:
                raise ValueError("execution_mode must be backend or device")
            device_id = str(data["device_id"])
            if not self.get_device(device_id):
                self.touch_device(device_id)
            now = now_shanghai()
            cur = self._execute(
                """INSERT INTO scheduled_sms_tasks
                (uuid,name,enabled,device_id,sim_id,receiver,content,interval_days,
                 execution_mode,next_run_at,sync_pending,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    data.get("uuid") or str(uuid.uuid4()),
                    data["name"],
                    int(bool(data.get("enabled", True))),
                    device_id,
                    int(data.get("sim_id", 0)),
                    data["receiver"],
                    data.get("content") or "",
                    max(1, int(data.get("interval_days", 180))),
                    mode,
                    data["next_run_at"],
                    int(mode == "device"),
                    now,
                    now,
                ),
            )
            task_id = int(cur.lastrowid)
            due = datetime.fromisoformat(data["next_run_at"])
            policy = {key: data.get(key, default) for key, default in (
                ("expected_iccid", None), ("grace_days", 3), ("max_retries", 3),
                ("retry_interval_minutes", 60), ("paused_reason", None))}
            policy.update(cycle_due_at=data["next_run_at"],
                          deadline_at=(due + timedelta(days=policy["grace_days"])).isoformat())
            self._execute("UPDATE scheduled_sms_tasks SET " + ",".join(f"{key}=?" for key in policy) + " WHERE id=?", (*policy.values(), task_id))
            if mode == "device":
                self.bump_device_schedule_version(device_id)
            return self.get_scheduled_sms_task(task_id) or {}

    def update_scheduled_sms_task(
        self, task_id: int, patch: dict[str, Any]
    ) -> dict[str, Any] | None:
        with self.transaction():
            current = self.get_scheduled_sms_task(task_id)
            if not current:
                return None
            allowed = {
                "name",
                "enabled",
                "device_id",
                "sim_id",
                "receiver",
                "content",
                "interval_days",
                "execution_mode",
                "next_run_at",
                "last_run_at",
                "last_status",
                "last_error",
                "last_command_id",
                "expected_iccid", "grace_days", "max_retries", "retry_interval_minutes", "paused_reason",
            }
            values: dict[str, Any] = {}
            for key, value in patch.items():
                if key not in allowed:
                    continue
                if key == "enabled":
                    value = int(bool(value))
                elif key in {"sim_id", "interval_days"} and value is not None:
                    value = int(value)
                elif key == "execution_mode" and value not in {"backend", "device"}:
                    raise ValueError("execution_mode must be backend or device")
                values[key] = value
            if values:
                if "next_run_at" in values:
                    due = datetime.fromisoformat(values["next_run_at"])
                    values.update(cycle_due_at=values["next_run_at"], retry_count=0, last_attempt_no=0, last_scheduled_ts=None,
                                  deadline_at=(due + timedelta(days=values.get("grace_days", current["grace_days"]))).isoformat())
                elif "grace_days" in values:
                    due = datetime.fromisoformat(current.get("cycle_due_at") or current["next_run_at"])
                    values["deadline_at"] = (due + timedelta(days=values["grace_days"])).isoformat()
                values["revision"] = int(current.get("revision") or 1) + 1
                if current.get("execution_mode") == "device" and (
                    values.get("execution_mode", "device") == "backend"
                    or values.get("device_id", current["device_id"])
                    != current["device_id"]
                ):
                    values["handoff_device_id"] = current["device_id"]
                values["updated_at"] = now_shanghai()
                if (
                    current.get("execution_mode") == "device"
                    or values.get("execution_mode") == "device"
                ):
                    values["sync_pending"] = 1
                assignments = ",".join(f"{key}=?" for key in values)
                self._execute(
                    f"UPDATE scheduled_sms_tasks SET {assignments} WHERE id=?",
                    tuple(values.values()) + (int(task_id),),
                )
            updated = self.get_scheduled_sms_task(task_id)
            old_device = str(current["device_id"])
            new_device = str((updated or current)["device_id"])
            if current.get("execution_mode") == "device":
                self.bump_device_schedule_version(old_device)
            if (
                updated
                and updated.get("execution_mode") == "device"
                and (
                    new_device != old_device
                    or current.get("execution_mode") != "device"
                )
            ):
                self.bump_device_schedule_version(new_device)
            return updated

    def delete_scheduled_sms_task(self, task_id: int) -> bool:
        with self.transaction():
            current = self.get_scheduled_sms_task(task_id)
            if not current:
                return False
            with self.transaction() as conn:
                if current.get("execution_mode") == "device":
                    conn.execute(
                        "UPDATE devices SET schedule_sync_pending=1,schedule_sync_version=schedule_sync_version+1,updated_at=? WHERE device_id=?",
                        (now_shanghai(), current["device_id"]),
                    )
                cur = conn.execute(
                    "DELETE FROM scheduled_sms_tasks WHERE id=?", (int(task_id),)
                )
                return cur.rowcount > 0

    @staticmethod
    def _claim_cutoff(now_iso: str, lease_seconds: int) -> str:
        try:
            parsed = datetime.fromisoformat(now_iso)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=ASIA_SHANGHAI)
        except (TypeError, ValueError):
            parsed = datetime.now(ASIA_SHANGHAI)
        return (parsed - timedelta(seconds=max(1, int(lease_seconds)))).isoformat()

    def claim_scheduled_sms_task(
        self,
        task_id: int,
        now_iso: str | None = None,
        lease_seconds: int = 120,
    ) -> dict[str, Any] | None:
        now_iso = now_iso or now_shanghai()
        cutoff = self._claim_cutoff(now_iso, lease_seconds)
        token = str(uuid.uuid4())
        with self.transaction() as conn:
            cur = conn.execute(
                """UPDATE scheduled_sms_tasks SET claim_token=?,claimed_at=?,updated_at=?
                WHERE id=? AND execution_mode='backend' AND handoff_device_id IS NULL AND sync_pending=0 AND paused_reason IS NULL AND expected_iccid IS NOT NULL
                AND (claim_token IS NULL OR claimed_at IS NULL OR claimed_at<?)""",
                (token, now_iso, now_iso, int(task_id), cutoff),
            )
            if cur.rowcount != 1:
                return None
            row = conn.execute(
                "SELECT * FROM scheduled_sms_tasks WHERE id=?", (int(task_id),)
            ).fetchone()
            return self._normalize_scheduled_sms_task(dict(row)) if row else None

    def claim_due_scheduled_sms_tasks(
        self, now_iso: str, limit: int = 20, lease_seconds: int = 120
    ) -> list[dict[str, Any]]:
        limit = min(100, max(1, int(limit)))
        cutoff = self._claim_cutoff(now_iso, lease_seconds)
        batch_token = str(uuid.uuid4())
        with self.transaction() as conn:
            ids = [
                int(row[0])
                for row in conn.execute(
                    """SELECT id FROM scheduled_sms_tasks
                    WHERE enabled=1 AND execution_mode='backend' AND next_run_at<=?
                    AND handoff_device_id IS NULL AND sync_pending=0 AND paused_reason IS NULL AND expected_iccid IS NOT NULL
                    AND (claim_token IS NULL OR claimed_at IS NULL OR claimed_at<?)
                    ORDER BY next_run_at ASC,id ASC LIMIT ?""",
                    (now_iso, cutoff, limit),
                ).fetchall()
            ]
            if not ids:
                return []
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"""UPDATE scheduled_sms_tasks
                SET claim_token=?,claimed_at=?,updated_at=?
                WHERE id IN ({placeholders})""",
                (batch_token, now_iso, now_iso, *ids),
            )
            rows = conn.execute(
                f"SELECT * FROM scheduled_sms_tasks WHERE id IN ({placeholders}) ORDER BY next_run_at,id",
                tuple(ids),
            ).fetchall()
            return [self._normalize_scheduled_sms_task(dict(row)) for row in rows]

    def update_scheduled_sms_run(
        self,
        task_id: int,
        command_id: str | None,
        status: str,
        error: str | None,
        next_run_at: str,
    ) -> None:
        with self.transaction():
            task = self.get_scheduled_sms_task(task_id)
            if not task:
                return
            if task.get("last_command_id") == command_id and task.get("last_status") in {"succeeded", "failed", "unknown"}:
                self._execute("UPDATE scheduled_sms_tasks SET claim_token=NULL,claimed_at=NULL WHERE id=?", (task_id,))
                return
            updates = {"last_run_at": now_shanghai(), "last_command_id": command_id,
                       "last_status": status, "last_error": error, "claim_token": None, "claimed_at": None,
                       "updated_at": now_shanghai(), "paused_reason": "awaiting_result"}
            if status in {"publish_failed", "not_submitted"}:
                updates.update(self.scheduled_outcome(task, "failed", retryable=status == "not_submitted"))
            elif status == "unknown":
                updates["paused_reason"] = "unknown"
            self._execute("UPDATE scheduled_sms_tasks SET " + ",".join(f"{key}=?" for key in updates) + " WHERE id=?", (*updates.values(), task_id))

    @staticmethod
    def scheduled_outcome(task: dict[str, Any], outcome: str, *, retryable: bool = False, error_code: str | None = None) -> dict[str, Any]:
        now = datetime.now(ASIA_SHANGHAI).replace(microsecond=0)
        due = datetime.fromisoformat(task.get("cycle_due_at") or task["next_run_at"])
        deadline = datetime.fromisoformat(task["deadline_at"]) if task.get("deadline_at") else due + timedelta(days=task.get("grace_days", 3))
        if outcome == "succeeded":
            next_due = now + timedelta(days=task["interval_days"])
            return {"last_success_at": now.isoformat(), "next_run_at": next_due.isoformat(),
                    "cycle_due_at": next_due.isoformat(), "deadline_at": (next_due + timedelta(days=task.get("grace_days", 3))).isoformat(),
                    "retry_count": 0, "paused_reason": None, "last_alert_at": None}
        if outcome == "unknown":
            return {"paused_reason": "unknown"}
        attempt = int(task.get("retry_count") or 0) + 1
        retry_at = now + timedelta(minutes=task.get("retry_interval_minutes", 60))
        if retryable and attempt <= task.get("max_retries", 3) and retry_at <= deadline:
            return {"retry_count": attempt, "next_run_at": retry_at.isoformat(), "paused_reason": None}
        return {"retry_count": min(attempt, task.get("max_retries", 3)), "paused_reason": error_code or
                ("deadline_exceeded" if now > deadline else "retry_exhausted" if retryable else "send_failed")}

    def resolve_scheduled_sms(self, task_id: int, outcome: str, note: str) -> dict[str, Any]:
        with self.transaction():
            task = self.get_scheduled_sms_task(task_id)
            if not task or task.get("paused_reason") not in {"unknown", "send_failed", "retry_exhausted", "deadline_exceeded"}:
                raise ValueError("task must be rebound or is still running")
            updates = self.scheduled_outcome(task, "succeeded") if outcome == "sent" else {
                "next_run_at": now_shanghai(), "cycle_due_at": now_shanghai(),
                "deadline_at": (datetime.now(ASIA_SHANGHAI) + timedelta(days=task["grace_days"])).replace(microsecond=0).isoformat(),
                "retry_count": 0, "paused_reason": None,
            }
            updates.update(revision=task["revision"] + 1, last_scheduled_ts=None, last_attempt_no=0,
                           resolution_note=note, resolved_at=now_shanghai(), last_command_id=None,
                           last_status="succeeded" if outcome == "sent" else "resolved_not_sent",
                           last_error=None, last_alert_at=None)
            self._execute("UPDATE scheduled_sms_tasks SET " + ",".join(f"{key}=?" for key in updates) + " WHERE id=?", (*updates.values(), task_id))
            if outcome == "sent" and task.get("expected_iccid"):
                self._execute("UPDATE sim_cards SET last_success_at=? WHERE iccid=?", (updates["last_success_at"], task["expected_iccid"]))
            if task["execution_mode"] == "device":
                self.bump_device_schedule_version(task["device_id"])
            return self.get_scheduled_sms_task(task_id)

    def update_scheduled_sms_result(self, payload: dict[str, Any]) -> bool:
        if payload.get("source") == "config":
            return False
        task_uuid = payload.get("schedule_task_uuid")
        task_id = payload.get("schedule_task_id") or payload.get("scheduled_task_id")
        if task_uuid:
            task = self._query_one(
                "SELECT * FROM scheduled_sms_tasks WHERE uuid=?", (str(task_uuid),)
            )
        else:
            try:
                task = self.get_scheduled_sms_task(int(task_id))
            except (ValueError, TypeError):
                return False
        if not task or str(payload.get("device_id") or "") != str(task["device_id"]):
            return False
        outcome = self.result_status(payload)
        if outcome == "succeeded" and task.get("expected_iccid") and payload.get("iccid") != task["expected_iccid"]:
            outcome = "unknown"
            payload = {**payload, "error": "success receipt is missing the expected SIM identity", "paused_reason": "unknown"}
        updates = {
            "last_status": outcome,
            "last_error": payload.get("error"),
            "updated_at": now_shanghai(),
        }
        execution_id = payload.get("execution_id")
        if execution_id:
            if task["execution_mode"] != "device" or task.get("handoff_device_id"):
                return False
            if payload.get("revision") != task.get("revision"):
                return False
            try:
                due, next_ts = int(payload["scheduled_ts"]), int(payload["next_run_ts"])
                last_run_at = datetime.fromtimestamp(due, ASIA_SHANGHAI).isoformat()
                next_run_at = datetime.fromtimestamp(next_ts, ASIA_SHANGHAI).isoformat()
            except (KeyError, ValueError, TypeError, OverflowError, OSError):
                return False
            modern = payload.get("schedule_result_protocol") == 2
            if modern:
                try:
                    attempt = int(payload["attempt_no"])
                    retry_count = int(payload.get("retry_count") or 0)
                    cycle_due_at = datetime.fromtimestamp(int(payload["cycle_due_ts"]), ASIA_SHANGHAI).isoformat()
                    deadline_at = datetime.fromtimestamp(int(payload["deadline_ts"]), ASIA_SHANGHAI).isoformat()
                    last_success_at = datetime.fromtimestamp(int(payload["last_success_ts"]), ASIA_SHANGHAI).isoformat() if payload.get("last_success_ts") else None
                    if attempt < 1 or retry_count < 0 or retry_count > 11 or next_ts < due:
                        return False
                except (KeyError, ValueError, TypeError, OverflowError, OSError):
                    return False
                if due < int(task.get("last_scheduled_ts") or 0) or (due == int(task.get("last_scheduled_ts") or 0) and attempt <= task.get("last_attempt_no", 0)):
                    return False
                updates.update(last_attempt_no=attempt, retry_count=retry_count,
                               paused_reason=payload.get("paused_reason"),
                               cycle_due_at=cycle_due_at, deadline_at=deadline_at)
                if last_success_at and outcome == "succeeded":
                    updates["last_success_at"] = last_success_at
            elif due <= int(task.get("last_scheduled_ts") or 0) or next_ts <= due:
                return False
            updates.update(
                last_execution_id=str(execution_id),
                last_scheduled_ts=due,
                last_run_at=last_run_at,
                next_run_at=next_run_at,
            )
        else:
            command_id = payload.get("command_id")
            if command_id:
                command = self.get_command(str(command_id))
                if not command or str(command["device_id"]) != str(task["device_id"]):
                    return False
                args = self._json_object(command.get("payload_json")).get("args", {})
                if args.get("manual_run"):
                    return False  # 设备任务的额外手动短信只进入短信/命令记录，不改变本地调度进度。
                if str(args.get("schedule_task_id")) != str(task["id"]):
                    return False
                if args.get("revision") is not None and args["revision"] != task["revision"]:
                    return False
                previous = (
                    self.get_command(task["last_command_id"])
                    if task.get("last_command_id")
                    else None
                )
                if previous and previous["id"] > command["id"]:
                    return False
                if (
                    previous
                    and previous["command_id"] == command_id
                    and task["last_status"] in {"succeeded", "failed"}
                ):
                    return False
                updates["last_command_id"] = command_id
                if outcome in {"succeeded", "failed", "unknown"}:
                    updates.update(self.scheduled_outcome(task, outcome, retryable=payload.get("retryable") is True,
                                                          error_code=payload.get("error_code")))
            elif task["execution_mode"] != "device":
                return False
            # 旧设备缺少执行标识，保留历史状态展示兼容，不推算下一周期。
        if outcome == "unknown":
            updates["paused_reason"] = "unknown"
        assignments = ",".join(f"{name}=?" for name in updates)
        cur = self._execute(
            f"UPDATE scheduled_sms_tasks SET {assignments} WHERE id=?",
            (*updates.values(), task["id"]),
        )
        if updates.get("last_success_at") and task.get("expected_iccid"):
            self._execute("UPDATE sim_cards SET last_success_at=? WHERE iccid=?", (updates["last_success_at"], task["expected_iccid"]))
        return cur.rowcount > 0

    def bump_device_schedule_version(self, device_id: str) -> None:
        self._execute(
            "UPDATE devices SET schedule_sync_version=schedule_sync_version+1,schedule_sync_pending=1 WHERE device_id=?",
            (device_id,),
        )
        self.mark_device_schedule_sync_pending(device_id, True)

    def acknowledge_schedule_sync(
        self, device_id: str, version: int, command_id: str
    ) -> bool:
        with self.transaction() as conn:
            cur = conn.execute(
                """UPDATE devices SET schedule_ack_version=?,schedule_sync_pending=0
                WHERE device_id=? AND schedule_sync_version=? AND schedule_sync_command_id=?""",
                (version, device_id, version, command_id),
            )
            if not cur.rowcount:
                return False
            conn.execute(
                "UPDATE scheduled_sms_tasks SET sync_pending=0 WHERE device_id=? AND execution_mode='device' AND handoff_device_id IS NULL",
                (device_id,),
            )
            handed = conn.execute(
                "SELECT DISTINCT device_id FROM scheduled_sms_tasks WHERE handoff_device_id=? AND device_id!=?",
                (device_id, device_id),
            ).fetchall()
            conn.execute(
                "UPDATE scheduled_sms_tasks SET handoff_device_id=NULL,sync_pending=CASE WHEN execution_mode='backend' THEN 0 ELSE 1 END WHERE handoff_device_id=?",
                (device_id,),
            )
            for row in handed:
                self.bump_device_schedule_version(row["device_id"])
            return True

    def mark_device_schedule_sync_pending(
        self, device_id: str, pending: bool = True
    ) -> bool:
        now = now_shanghai()
        with self.transaction() as conn:
            device_cur = conn.execute(
                "UPDATE devices SET schedule_sync_pending=?,updated_at=? WHERE device_id=?",
                (int(bool(pending)), now, device_id),
            )
            conn.execute(
                """UPDATE scheduled_sms_tasks SET sync_pending=?,updated_at=?
                WHERE device_id=? AND execution_mode='device'""",
                (int(bool(pending)), now, device_id),
            )
            return device_cur.rowcount > 0

    def device_schedule_sync_pending(self, device_id: str) -> bool:
        row = self._query_one(
            "SELECT schedule_sync_pending FROM devices WHERE device_id=?", (device_id,)
        )
        return bool(row and row["schedule_sync_pending"])

    # ==================== Compact data/config management ====================

    def enqueue_notification_deliveries(
        self,
        event_key: str,
        event_type: str,
        payload: dict[str, Any],
        channels: list[dict[str, Any]],
    ) -> int:
        now = now_shanghai()
        count = 0
        safe = self._strip_command_secrets(payload)
        with self.transaction() as conn:
            for channel in channels:
                cur = conn.execute(
                    """INSERT OR IGNORE INTO notification_deliveries
                    (event_key,event_type,device_id,channel_uuid,payload_json,next_attempt_at,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?)""",
                    (
                        event_key,
                        event_type,
                        payload.get("device_id"),
                        channel["uuid"],
                        json.dumps(safe, ensure_ascii=False),
                        now,
                        now,
                        now,
                    ),
                )
                count += cur.rowcount
        return count

    def reconcile_sms_fallback(self, payload: dict[str, Any]) -> None:
        """Persist device completion even on a duplicate SMS; stop unsent cloud jobs."""
        if payload.get("receipt_protocol") != 1 or not payload.get("message_id"):
            return
        device_id, message_id = str(payload["device_id"]), str(payload["message_id"])
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT id,raw_json FROM sms_messages WHERE device_id=? AND message_id=? AND direction='inbound'",
                (device_id, message_id),
            ).fetchone()
            if not row:
                return
            raw = self._json_object(row["raw_json"])
            incoming = payload.get("fallback_state")
            if raw.get("fallback_state") != "sent" and incoming in {"sending", "sent", "failed"}:
                raw["fallback_state"] = incoming
                conn.execute(
                    "UPDATE sms_messages SET raw_json=? WHERE id=?",
                    (json.dumps(raw, ensure_ascii=False), row["id"]),
                )
            if raw.get("fallback_state") == "sent":
                conn.execute(
                    """UPDATE notification_deliveries SET status='suppressed',
                    last_error='device fallback completed',updated_at=?
                    WHERE event_key=? AND status IN ('pending','failed')""",
                    (now_shanghai(), f"sms_received:{device_id}:{row['id']}"),
                )

    def sms_receipt(self, device_id: str, message_id: str) -> dict[str, Any] | None:
        row = self._query_one(
            "SELECT id,raw_json FROM sms_messages WHERE device_id=? AND message_id=? AND direction='inbound'",
            (device_id, message_id),
        )
        if not row or self._json_object(row["raw_json"]).get("receipt_protocol") != 1:
            return None
        deliveries = self._query(
            "SELECT status FROM notification_deliveries WHERE event_key=?",
            (f"sms_received:{device_id}:{row['id']}",),
        )
        states = {item["status"] for item in deliveries}
        raw = self._json_object(row["raw_json"])
        receipt = {"message_id": message_id, "stored": True, "notification": self._sms_notification_status(raw, states)}
        if raw.get("fallback_state") == "failed":
            receipt["fallback_state"] = "failed"
        return receipt

    @staticmethod
    def _sms_notification_status(raw: dict[str, Any], states: set[str]) -> str:
        if raw.get("fallback_state") == "sent":
            return "fallback"
        if not states:
            return "not_requested"
        if states <= {"sent", "suppressed"}:
            return "delivered"
        if states & {"pending", "sending"}:
            return "pending"
        return "failed"

    def claim_notification_delivery(self) -> dict[str, Any] | None:
        now = now_shanghai()
        cutoff = self._claim_cutoff(now, 120)
        with self.transaction() as conn:
            conn.execute(
                """UPDATE notification_deliveries SET status='failed',
                last_error='delivery lease expired; final result unknown',
                claim_token=NULL,claimed_at=NULL,updated_at=?
                WHERE status='sending' AND claimed_at<? AND attempts>=3""",
                (now, cutoff),
            )
            row = conn.execute(
                """SELECT * FROM notification_deliveries
                WHERE attempts<3 AND ((status='pending' AND next_attempt_at<=?)
                   OR (status='sending' AND claimed_at<?))
                ORDER BY id LIMIT 1""",
                (now, cutoff),
            ).fetchone()
            if not row:
                return None
            token = str(uuid.uuid4())
            conn.execute(
                "UPDATE notification_deliveries SET status='sending',claim_token=?,claimed_at=?,attempts=attempts+1 WHERE id=?",
                (token, now, row["id"]),
            )
            return {
                **dict(row),
                "claim_token": token,
                "attempts": int(row["attempts"]) + 1,
            }

    def finish_notification_delivery(
        self, item: dict[str, Any], error: str | None
    ) -> None:
        status = (
            "sent"
            if error is None
            else ("failed" if item["attempts"] >= 3 else "pending")
        )
        payload = self._json_object(item.get("payload_json"))
        if error is not None and item.get("event_type") == "sms_received":
            receipt = self.sms_receipt(str(item.get("device_id") or ""), str(payload.get("message_id") or ""))
            if receipt and receipt["notification"] == "fallback":
                status = "suppressed"
        next_at = (
            (datetime.now(ASIA_SHANGHAI) + timedelta(seconds=30 * item["attempts"]))
            .replace(microsecond=0)
            .isoformat()
        )
        self._execute(
            """UPDATE notification_deliveries SET status=?,last_error=?,next_attempt_at=?,
            claim_token=NULL,claimed_at=NULL,updated_at=? WHERE id=? AND claim_token=?""",
            (status, error, next_at, now_shanghai(), item["id"], item["claim_token"]),
        )

    # ==================== MQTT dead letters ====================

    MAX_MQTT_DEAD_LETTERS = 1000
    _DEAD_LETTER_ERROR_LIMIT = 4000

    def record_mqtt_dead_letter(
        self, topic: str, payload: dict[str, Any], error: str
    ) -> None:
        """Keep a permanently failing MQTT message; replays bump count/last_seen."""
        safe = self._strip_command_secrets(payload)
        parts = topic.split("/")
        device_id = parts[1] if len(parts) >= 2 and parts[1] else None
        stable = (
            payload.get("message_id")
            or payload.get("command_id")
            or payload.get("execution_id")
        )
        if stable not in (None, ""):
            dedupe_key = f"{topic}#id:{stable}"
        else:
            canonical = json.dumps(safe, ensure_ascii=False, sort_keys=True, default=str)
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            dedupe_key = f"{topic}#sha256:{digest}"
        now = now_shanghai()
        with self.transaction() as conn:
            conn.execute(
                """INSERT INTO mqtt_dead_letters
                (dedupe_key,topic,device_id,payload_json,error,count,created_at,last_seen)
                VALUES (?,?,?,?,?,1,?,?)
                ON CONFLICT(dedupe_key) DO UPDATE SET
                    payload_json=excluded.payload_json,error=excluded.error,
                    count=mqtt_dead_letters.count+1,last_seen=excluded.last_seen""",
                (
                    dedupe_key,
                    topic,
                    device_id,
                    json.dumps(safe, ensure_ascii=False, default=str),
                    str(error)[: self._DEAD_LETTER_ERROR_LIMIT],
                    now,
                    now,
                ),
            )
            conn.execute(
                """DELETE FROM mqtt_dead_letters WHERE id NOT IN (
                    SELECT id FROM mqtt_dead_letters ORDER BY last_seen DESC, id DESC LIMIT ?)""",
                (int(self.MAX_MQTT_DEAD_LETTERS),),
            )

    def mqtt_dead_letter_count(self) -> int:
        row = self._query_one("SELECT COUNT(*) AS count FROM mqtt_dead_letters")
        return int((row or {}).get("count") or 0)

    def delivery_diagnostics(self) -> dict[str, int]:
        rows = self._query(
            "SELECT status,COUNT(*) AS count FROM notification_deliveries GROUP BY status"
        )
        counts = {row["status"]: row["count"] for row in rows}
        counts["schedule_sync_pending"] = (
            self._query_one(
                "SELECT COUNT(*) AS count FROM devices WHERE schedule_sync_pending=1"
            )
            or {}
        ).get("count", 0)
        return counts

    def _dataset_sql(
        self, dataset: str, filters: dict[str, Any]
    ) -> tuple[str, str, list[Any], str]:
        normalized = str(dataset).strip().lower()
        if normalized == "sms":
            where, params, join = self._sms_filter_sql(filters)
            return "sms_messages", where, params, join
        raise ValueError("dataset must be sms")

    def export_records_csv(self, dataset: str, filters: dict[str, Any]) -> str:
        return "".join(self.iter_records_csv(dataset, filters))

    def iter_records_csv(self, dataset: str, filters: dict[str, Any]):
        table, where, params, join = self._dataset_sql(dataset, dict(filters or {}))
        prefix = "s."
        columns = [
            "id",
            "device_id",
            "message_id",
            "command_id",
            "direction",
            "sender",
            "receiver",
            "content",
            "sim_id",
            "iccid",
            "imsi",
            "status",
            "error",
            "ts",
            "created_at",
        ]
        projection = ",".join(prefix + column for column in columns)
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        yield output.getvalue()
        # 独立只读连接保持一致快照；每次读取 500 行，不占用应用写锁。
        with closing(self.connect()) as conn:
            cursor = conn.execute(
                f"SELECT {projection} FROM {table} {prefix.rstrip('.')} {join} "
                f"WHERE {where} ORDER BY {prefix}created_at DESC,{prefix}id DESC",
                tuple(params),
            )
            while batch := cursor.fetchmany(500):
                output.seek(0)
                output.truncate(0)
                for row in batch:
                    safe = {}
                    for key, value in dict(row).items():
                        text = str(value) if value is not None else ""
                        safe[key] = (
                            "'" + text
                            if text.lstrip(" \t\r\n").startswith(("=", "+", "-", "@"))
                            or text.startswith(("\t", "\r", "\n"))
                            else text
                        )
                    writer.writerow(safe)
                yield output.getvalue()

    def wal_checkpoint(self) -> None:
        with self._lock, closing(self.connect()) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
