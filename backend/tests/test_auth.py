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

    def test_get_client_ip_walks_multihop_forwarded_for_right_to_left(self) -> None:
        from types import SimpleNamespace
        from backend.api_utils import get_client_ip

        trusted = ("127.0.0.1", "172.16.0.0/12", "192.168.0.0/16")

        # 外层反代/隧道 -> frontend Nginx -> backend：即使 Nginx 将 X-Real-IP 覆盖为外层代理 IP，
        # 仍应自右向左跳过受信任代理并提取真实访客 IP，同时忽略客户端伪造的左侧 IP。
        multihop_req = SimpleNamespace(
            client=SimpleNamespace(host="172.18.0.3"),
            headers={
                "X-Real-IP": "192.168.1.2",
                "X-Forwarded-For": "1.2.3.4, 203.0.113.55, 192.168.1.2",
            },
        )
        self.assertEqual(get_client_ip(multihop_req, trusted), "203.0.113.55")

        # 外层代理不在受信任列表时，必须停在外层代理 IP，禁止信任其左侧内容
        untrusted_outer = SimpleNamespace(
            client=SimpleNamespace(host="172.18.0.3"),
            headers={
                "X-Real-IP": "198.51.100.77",
                "X-Forwarded-For": "203.0.113.55, 198.51.100.77",
            },
        )
        self.assertEqual(get_client_ip(untrusted_outer, trusted), "198.51.100.77")

        # 链路全部位于受信任内网时返回最左侧有效 IP（内网真实客户端）
        lan_client = SimpleNamespace(
            client=SimpleNamespace(host="172.18.0.3"),
            headers={
                "X-Real-IP": "192.168.1.2",
                "X-Forwarded-For": "192.168.1.50, 192.168.1.2",
            },
        )
        self.assertEqual(get_client_ip(lan_client, trusted), "192.168.1.50")

        # 遇到非法 token 时停止解析，返回右侧最近有效 IP
        malformed_left = SimpleNamespace(
            client=SimpleNamespace(host="172.18.0.3"),
            headers={
                "X-Real-IP": "192.168.1.2",
                "X-Forwarded-For": "not-an-ip, 192.168.1.2",
            },
        )
        self.assertEqual(get_client_ip(malformed_left, trusted), "192.168.1.2")

        # 非受信任直连 peer 必须忽略 X-Forwarded-For
        direct_spoof = SimpleNamespace(
            client=SimpleNamespace(host="198.51.100.9"),
            headers={"X-Forwarded-For": "203.0.113.55"},
        )
        self.assertEqual(get_client_ip(direct_spoof, trusted), "198.51.100.9")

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
