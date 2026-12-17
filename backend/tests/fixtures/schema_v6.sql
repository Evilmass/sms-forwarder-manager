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
PRAGMA user_version=6;
