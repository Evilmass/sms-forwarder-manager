from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.db import Database
from backend.main import create_app
from backend.tests.helpers import FakeMqttService, TEST_NOTIFICATION_KEY


def _settings(path: Path, **changes) -> Settings:
    base = Settings(
        db_path=path,
        mqtt_enabled=False,
        mqtt_host="127.0.0.1",
        mqtt_port=2883,
        mqtt_username="",
        mqtt_password="",
        mqtt_client_id="test",
        mqtt_tls=False,
        mqtt_qos=1,
        command_token="test-command-token",
        default_device_model="air8000",
        public_base_url="http://testserver",
        auth_enabled=False,
        auth_username="admin",
        auth_password="admin",
        jwt_secret="test-jwt-secret",
        allow_insecure_defaults=True,
        log_dir=path.parent / "logs",
        notification_encryption_key=TEST_NOTIFICATION_KEY,
    )
    return replace(base, **changes)


def test_database_initialization_occurs_in_lifespan_only() -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "lifespan.db"
        settings = _settings(path)
        app = create_app(
            settings=settings,
            db=Database(path),
            mqtt_service=FakeMqttService(enabled=False),
        )
        assert not path.exists()
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
            assert path.exists()
            log_files = list(settings.log_dir.rglob("*.log"))
            assert len(log_files) == 1
            assert "backend starting" in log_files[0].read_text(encoding="utf-8")
        assert "backend stopped" in log_files[0].read_text(encoding="utf-8")


def test_importing_main_does_not_touch_configured_database() -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "import-must-not-create.db"
        environment = dict(os.environ)
        environment["DB_PATH"] = str(path)
        completed = subprocess.run(
            [sys.executable, "-B", "-c", "import backend.main"],
            cwd=Path(__file__).resolve().parents[2],
            env=environment,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert completed.returncode == 0, completed.stderr
        assert not path.exists()


def test_removed_routes_and_pagination_contract() -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "api.db"
        app = create_app(
            settings=_settings(path),
            db=Database(path),
            mqtt_service=FakeMqttService(enabled=False),
        )
        with TestClient(app) as client:
            for method, route in (
                ("get", "/api/locations"),
                ("get", "/api/settings/wifi"),
                ("get", "/api/settings/mqtt"),
                ("post", "/api/events/ingest"),
                ("get", "/api/logs"),
                ("get", "/api/devices/missing/realtime-logs"),
                ("put", "/api/devices/missing/log-reporting"),
            ):
                assert getattr(client, method)(route).status_code == 404
            response = client.get("/api/devices", params={"page_size": 201})
            assert response.status_code == 422


def test_unhealthy_mqtt_returns_http_503() -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "health.db"
        settings = _settings(path, mqtt_enabled=True)
        mqtt = FakeMqttService(enabled=True)
        mqtt.last_error = "not connected"
        app = create_app(settings=settings, db=Database(path), mqtt_service=mqtt)
        with TestClient(app) as client:
            mqtt.started = False
            response = client.get("/health")
            assert response.status_code == 503
            assert response.json()["ok"] is False


def test_login_rate_limit_ignores_spoofed_forwarded_for() -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "auth.db"
        settings = _settings(
            path,
            auth_enabled=True,
            login_max_attempts=1,
            login_window_seconds=60,
            login_block_seconds=60,
        )
        app = create_app(
            settings=settings,
            db=Database(path),
            mqtt_service=FakeMqttService(enabled=False),
        )
        with TestClient(app) as client:
            first = client.post(
                "/api/auth/login",
                headers={"X-Forwarded-For": "198.51.100.1"},
                json={"username": "wrong", "password": "wrong"},
            )
            second = client.post(
                "/api/auth/login",
                headers={"X-Forwarded-For": "198.51.100.2"},
                json={"username": "wrong", "password": "wrong"},
            )
            assert first.status_code == 401
            assert second.status_code == 429


def test_login_rate_limit_isolates_visitors_behind_trusted_multihop_proxy() -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "auth-proxy.db"
        settings = _settings(
            path,
            auth_enabled=True,
            login_max_attempts=1,
            login_window_seconds=60,
            login_block_seconds=60,
            trusted_proxy_ips=("172.16.0.0/12", "192.168.0.0/16"),
        )
        app = create_app(
            settings=settings,
            db=Database(path),
            mqtt_service=FakeMqttService(enabled=False),
        )
        with TestClient(app, client=("172.18.0.3", 50000)) as client:
            # 访客 A 输错密码被限流（即使外层反代被 Nginx 覆盖到 X-Real-IP）
            a_first = client.post(
                "/api/auth/login",
                headers={
                    "X-Real-IP": "192.168.1.2",
                    "X-Forwarded-For": "198.51.100.10, 192.168.1.2",
                },
                json={"username": "admin", "password": "wrong"},
            )
            a_second = client.post(
                "/api/auth/login",
                headers={
                    "X-Real-IP": "192.168.1.2",
                    "X-Forwarded-For": "198.51.100.10, 192.168.1.2",
                },
                json={"username": "admin", "password": "wrong"},
            )
            # 访客 B 走同一外层反代（X-Real-IP 相同），不应受访客 A 封禁影响
            b_login = client.post(
                "/api/auth/login",
                headers={
                    "X-Real-IP": "192.168.1.2",
                    "X-Forwarded-For": "203.0.113.20, 192.168.1.2",
                },
                json={"username": "admin", "password": "admin"},
            )
            assert a_first.status_code == 401
            assert a_second.status_code == 429
            assert b_login.status_code == 200
            assert b_login.json()["ok"] is True
