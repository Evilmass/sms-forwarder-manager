from __future__ import annotations

import unittest
from pathlib import Path

import bcrypt

from backend.auth import verify_admin, verify_password
from backend.config import Settings


def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode()


class AuthPasswordTests(unittest.TestCase):
    def test_hash_and_verify_password(self) -> None:
        hashed = _hash_password("secret-password")

        self.assertTrue(hashed.startswith("$2b$"))
        self.assertTrue(verify_password("secret-password", hashed))
        self.assertFalse(verify_password("wrong-password", hashed))

    def test_verify_long_password_fails_without_exception(self) -> None:
        hashed = _hash_password("secret-password")

        self.assertFalse(verify_password("x" * 73, hashed))

    def test_invalid_hash_fails_without_exception(self) -> None:
        self.assertFalse(verify_password("secret-password", "not-a-bcrypt-hash"))

    def test_verify_admin_accepts_bcrypt_2y_prefix(self) -> None:
        hashed = _hash_password("password")
        settings = Settings(
            db_path=Path("unused.db"),
            mqtt_enabled=False,
            mqtt_host="127.0.0.1",
            mqtt_port=1883,
            mqtt_username="",
            mqtt_password="",
            mqtt_client_id="test",
            mqtt_tls=False,
            mqtt_qos=1,
            default_device_model="air8000",
            command_token="test",
            public_base_url="http://test",
            auth_password="$2y$" + hashed[4:],
            jwt_secret="test",
            allow_insecure_defaults=True,
        )
        self.assertTrue(verify_admin("password", settings))

    def test_production_security_issues_validate_emqx_mqtt_and_jwt_algorithm(self) -> None:
        hashed = _hash_password("strong-admin-password")
        base = Settings(
            db_path=Path("unused.db"),
            mqtt_enabled=True,
            mqtt_host="emqx",
            mqtt_port=1883,
            mqtt_username="backend",
            mqtt_password="strong-mqtt-password",
            mqtt_client_id="sms-cluster-backend",
            mqtt_tls=False,
            mqtt_qos=1,
            default_device_model="air8000",
            command_token="strong-random-command-token",
            public_base_url="http://127.0.0.1",
            auth_enabled=True,
            auth_username="admin",
            auth_password=hashed,
            jwt_secret="a" * 40,
            jwt_algorithm="HS256",
            allow_insecure_defaults=False,
            notification_encryption_key="MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
        )
        import os
        from unittest.mock import patch

        with patch.dict(
            os.environ,
            {
                "EMQX_ADMIN_PASSWORD": "strong-emqx-password",
                "EMQX_NODE__COOKIE": "<replace-with-random-emqx-cookie>",
            },
            clear=False,
        ):
            issues = base.security_issues()
            self.assertTrue(any("EMQX_NODE__COOKIE" in item for item in issues))

        from dataclasses import replace

        bad_algo = replace(base, jwt_algorithm="none")
        self.assertTrue(any("JWT_ALGORITHM" in item for item in bad_algo.security_issues()))

        bad_mqtt = replace(base, mqtt_password="")
        self.assertTrue(any("MQTT_PASSWORD" in item for item in bad_mqtt.security_issues()))

        bad_token = replace(base, command_token="change-me-strong-token")
        self.assertTrue(any("COMMAND_TOKEN" in item for item in bad_token.security_issues()))

    def test_get_client_ip_only_trusts_configured_proxies_or_loopback(self) -> None:
        from types import SimpleNamespace
        from backend.api_utils import get_client_ip

        private_req = SimpleNamespace(
            client=SimpleNamespace(host="192.168.1.50"),
            headers={"X-Real-IP": "203.0.113.9"},
        )
        self.assertEqual(get_client_ip(private_req), "192.168.1.50")
        self.assertEqual(
            get_client_ip(private_req, ("192.168.1.0/24",)), "203.0.113.9"
        )
        loopback_req = SimpleNamespace(
            client=SimpleNamespace(host="127.0.0.1"),
            headers={"X-Real-IP": "203.0.113.9"},
        )
        self.assertEqual(get_client_ip(loopback_req), "203.0.113.9")

    def test_pyjwt_roundtrip_and_reject_none_algorithm(self) -> None:
        from backend.auth import create_auth_token, decode_auth_token

        token = create_auth_token("admin", "s" * 40, "HS256", 10)
        decoded = decode_auth_token(token, "s" * 40, "HS256")
        self.assertEqual(decoded["sub"], "admin")
        self.assertIsNone(decode_auth_token(token, "wrong" * 8, "HS256"))
        with self.assertRaises(ValueError):
            create_auth_token("admin", "s" * 40, "none", 10)


if __name__ == "__main__":
    unittest.main()
