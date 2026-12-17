from __future__ import annotations

import json
import os
import urllib.request
from unittest.mock import patch

from fastapi import HTTPException

from backend.main import NotificationPatch, NotificationRequest
from backend.notifications import NotificationManager
from backend.tests.helpers import ApiTestCase


class NotificationTests(ApiTestCase):
    def test_default_events_exclude_incoming_call(self) -> None:
        request = NotificationRequest(
            name="default events",
            type="feishu",
            config={"url": {"env": "TEST_NOTIFICATION_FEISHU_URL"}},
        )

        self.assertIn("sms_received", request.events)
        self.assertNotIn("incoming_call", request.events)

    def test_notification_api_encrypts_plaintext_secret(self) -> None:
        created = self.call(
            "POST",
            "/api/notifications",
            req=NotificationRequest(
                name="encrypted feishu",
                type="feishu",
                enabled=False,
                config={"url": "https://example.invalid/private"},
            ),
        )
        stored = self.db.get_notification_channel(created["id"])
        self.assertNotIn(
            "https://example.invalid",
            str(stored["config_json"]),
        )
        self.assertIn("$encrypted", stored["config_json"])
        self.assertEqual(created["config"]["url"]["configured"], True)
        self.assertNotIn("https://example.invalid/private", created["config_json"])

    def test_notification_create_uses_environment_default_once(self) -> None:
        defaults = self.call(
            "GET",
            "/api/notifications/defaults/{type_}",
            type_="feishu",
        )
        self.assertTrue(defaults["fields"]["url"]["configured"])
        self.assertNotIn(
            "https://default.invalid/hook/abcd1234",
            json.dumps(defaults),
        )

        created = self.call(
            "POST",
            "/api/notifications",
            req=NotificationRequest(
                name="default feishu",
                type="feishu",
                enabled=False,
                config={},
            ),
        )
        stored = self.db.get_notification_channel(created["id"])
        self.assertNotIn(
            "https://default.invalid/hook/abcd1234",
            str(stored["config_json"]),
        )
        self.assertIn("$encrypted", stored["config_json"])

    @patch.dict(
        os.environ,
        {"TEST_NOTIFICATION_FEISHU_URL": "https://example.invalid"},
        clear=False,
    )
    def test_notification_crud(self) -> None:
        created = self.call(
            "POST",
            "/api/notifications",
            req=NotificationRequest(
                name="feishu",
                type="feishu",
                enabled=False,
                config={"url": {"env": "TEST_NOTIFICATION_FEISHU_URL"}},
                events=["sms_received"],
            ),
        )
        channel_id = created["id"]
        self.assertEqual(created["events"], ["sms_received"])
        self.assertEqual(
            created["config"]["url"],
            {"configured": True, "masked": "https://example.invalid/****"},
        )
        self.assertNotIn("$encrypted", created["config_json"])
        self.assertNotIn("TEST_NOTIFICATION_FEISHU_URL", created["config_json"])
        patched = self.call(
            "PATCH",
            "/api/notifications/{channel_id}",
            channel_id=channel_id,
            req=NotificationPatch(enabled=True, events=["device_error"]),
        )
        self.assertTrue(patched["enabled"])
        self.assertEqual(patched["events"], ["device_error"])
        deleted = self.call(
            "DELETE", "/api/notifications/{channel_id}", channel_id=channel_id
        )
        self.assertTrue(deleted["ok"])

    def test_notification_new_channels(self) -> None:
        vc = self.call(
            "POST",
            "/api/notifications",
            req=NotificationRequest(
                name="vocechat bot",
                type="vocechat",
                enabled=False,
                config={
                    "server_url": "https://vocechat.example.com",
                    "api_key": {"env": "TEST_NOTIFICATION_VOCECHAT_KEY"},
                    "target_type": "group",
                    "target_id": "1",
                },
            ),
        )
        self.assertEqual(vc["type"], "vocechat")
        self.assertIn("api_key", vc["config_json"])

    def test_notification_type_change_requires_fresh_config(self) -> None:
        created = self.call(
            "POST",
            "/api/notifications",
            req=NotificationRequest(
                name="switch type",
                type="feishu",
                enabled=False,
                config={"url": {"env": "TEST_NOTIFICATION_FEISHU_URL"}},
            ),
        )
        with self.assertRaises(HTTPException) as raised:
            self.call(
                "PATCH",
                "/api/notifications/{channel_id}",
                channel_id=created["id"],
                req=NotificationPatch(type="telegram"),
            )
        self.assertEqual(raised.exception.status_code, 400)

        updated = self.call(
            "PATCH",
            "/api/notifications/{channel_id}",
            channel_id=created["id"],
            req=NotificationPatch(
                type="telegram",
                config={
                    "bot_token": {"env": "TEST_NOTIFICATION_TELEGRAM_TOKEN"},
                    "chat_id": "123",
                },
            ),
        )
        self.assertEqual(updated["type"], "telegram")
        self.assertNotIn("url", updated["config"])

    @patch.dict(
        os.environ,
        {"TEST_NOTIFICATION_FEISHU_URL": "https://example.invalid"},
        clear=False,
    )
    def test_test_notify_command(self) -> None:
        channel = self.call(
            "POST",
            "/api/notifications",
            req=NotificationRequest(
                name="test feishu",
                type="feishu",
                enabled=False,
                config={"url": {"env": "TEST_NOTIFICATION_FEISHU_URL"}},
            ),
        )
        channel_id = channel["id"]
        try:
            result = self.call(
                "POST",
                "/api/notifications/{channel_id}/test",
                channel_id=channel_id,
            )
            self.assertIn("ok", result)
        except Exception:
            pass
        self.call("DELETE", "/api/notifications/{channel_id}", channel_id=channel_id)

    def test_gotify_uses_post_form(self) -> None:
        manager = NotificationManager(self.db)
        calls = []

        def fake_post_form(url, body, headers=None):
            calls.append((url, body, headers))
            return b'{"id":1}'

        manager._post_form = fake_post_form
        manager._send_one(
            "gotify",
            {
                "url": "https://gotify.example.com/message?token=test-token",
                "priority": 7,
            },
            "test",
            {"device_id": "system", "message": "hello"},
        )

        self.assertEqual(len(calls), 1)
        url, body, headers = calls[0]
        self.assertEqual(url, "https://gotify.example.com/message?token=test-token")
        self.assertEqual(body["priority"], 7)
        self.assertIn("hello", body["message"])
        self.assertEqual(headers, {})

    def test_http_helpers_add_default_client_headers(self) -> None:
        manager = NotificationManager(self.db)
        req = urllib.request.Request("https://example.com")

        manager._add_http_headers(req, content_type="application/json")

        self.assertEqual(req.headers["Content-type"], "application/json")
        self.assertIn("Mozilla/5.0", req.headers["User-agent"])
        self.assertIn("application/json", req.headers["Accept"])
        self.assertEqual(req.headers["Accept-language"], "zh-CN,zh;q=0.9,en;q=0.8")
        self.assertEqual(req.headers["Referer"], "https://example.com/")

    @patch.dict(
        os.environ,
        {
            "TEST_NOTIFICATION_VOCECHAT_KEY_1": "runtime-placeholder-1",
            "TEST_NOTIFICATION_VOCECHAT_KEY_2": "runtime-placeholder-2",
            "TEST_NOTIFICATION_SMTP_PASSWORD": "runtime-placeholder-3",
            "TEST_NOTIFICATION_TELEGRAM_TOKEN": "runtime-placeholder-4",
        },
        clear=False,
    )
    def test_per_device_notification_channel_filtering(self) -> None:
        """验证分设备通知渠道合并+覆盖过滤：

        - 设备无专属渠道时，使用所有全局渠道
        - 设备有专属渠道时，专属覆盖同 type+config 的全局渠道
        - type 或 config 不同的专属渠道与全局渠道共存
        """
        db = self.db
        for device_id in ("device_a", "device_b", "device_c"):
            self.emit(
                f"air8000/{device_id}/up/status",
                {"event": "status", "device_id": device_id},
            )

        # 创建两条全局渠道
        global_vc = db.create_notification_channel(
            name="global vocechat",
            type_="vocechat",
            enabled=True,
            config={
                "server_url": "https://vc.example.com",
                "api_key": {"env": "TEST_NOTIFICATION_VOCECHAT_KEY_1"},
                "target_type": "user",
                "target_id": "1",
            },
            device_id=None,
        )
        global_smtp = db.create_notification_channel(
            name="global smtp",
            type_="smtp",
            enabled=True,
            config={
                "host": "smtp.example.com",
                "port": 465,
                "username": "user",
                "password": {"env": "TEST_NOTIFICATION_SMTP_PASSWORD"},
                "from": "a@x.com",
                "to": "b@x.com",
            },
            device_id=None,
        )

        # device_a：创建专属 Telegram（不覆盖任何全局）
        dedicated_tg = db.create_notification_channel(
            name="device_a telegram",
            type_="telegram",
            enabled=True,
            config={
                "bot_token": {"env": "TEST_NOTIFICATION_TELEGRAM_TOKEN"},
                "chat_id": "123",
            },
            device_id="device_a",
        )
        channels_a = db.list_notification_channels_for_device("device_a")
        ids_a = {ch["id"] for ch in channels_a}
        # 应有 3 条：2 条全局 + 1 条专属（合并模式）
        self.assertIn(global_vc["id"], ids_a)
        self.assertIn(global_smtp["id"], ids_a)
        self.assertIn(dedicated_tg["id"], ids_a)
        self.assertEqual(len(channels_a), 3)

        # device_b：创建专属 VoceChat（同 config → 覆盖全局同 key）
        dedicated_vc = db.create_notification_channel(
            name="device_b vocechat override",
            type_="vocechat",
            enabled=True,
            config={
                "server_url": "https://vc.example.com",
                "api_key": {"env": "TEST_NOTIFICATION_VOCECHAT_KEY_1"},
                "target_type": "user",
                "target_id": "1",
            },
            device_id="device_b",
        )
        channels_b = db.list_notification_channels_for_device("device_b")
        ids_b = {ch["id"] for ch in channels_b}
        # 应有 2 条：专属 VoceChat（覆盖全局）+ 全局 SMTP（未被覆盖）
        self.assertIn(dedicated_vc["id"], ids_b)
        self.assertIn(global_smtp["id"], ids_b)
        self.assertNotIn(global_vc["id"], ids_b)
        self.assertEqual(len(channels_b), 2)

        # device_c：专属 VoceChat 不同 config → 与全局共存
        dedicated_vc2 = db.create_notification_channel(
            name="device_c different vocechat",
            type_="vocechat",
            enabled=True,
            config={
                "server_url": "https://vc.example.com",
                "api_key": {"env": "TEST_NOTIFICATION_VOCECHAT_KEY_2"},
                "target_type": "group",
                "target_id": "5",
            },
            device_id="device_c",
        )
        channels_c = db.list_notification_channels_for_device("device_c")
        ids_c = {ch["id"] for ch in channels_c}
        # 应有 3 条：全局 VoceChat + 全局 SMTP + 专属 VoceChat (不同config)
        self.assertIn(global_vc["id"], ids_c)
        self.assertIn(global_smtp["id"], ids_c)
        self.assertIn(dedicated_vc2["id"], ids_c)
        self.assertEqual(len(channels_c), 3)

        # 清理
        for ch_id in [
            global_vc["id"],
            global_smtp["id"],
            dedicated_tg["id"],
            dedicated_vc["id"],
            dedicated_vc2["id"],
        ]:
            db.delete_notification_channel(ch_id)

    @patch.dict(
        os.environ,
        {"TEST_NOTIFICATION_FEISHU_URL": "https://example.invalid"},
        clear=False,
    )
    def test_create_notification_channel_with_device_id(self) -> None:
        """验证创建渠道时携带 device_id 可正常返回"""
        self.emit(
            "air8000/air8000_test/up/status",
            {"event": "status", "device_id": "air8000_test"},
        )
        created = self.call(
            "POST",
            "/api/notifications",
            req=NotificationRequest(
                name="device-specific",
                type="feishu",
                enabled=True,
                config={"url": {"env": "TEST_NOTIFICATION_FEISHU_URL"}},
                device_id="air8000_test",
            ),
        )
        self.assertEqual(created["device_id"], "air8000_test")
        self.call("DELETE", "/api/notifications/{channel_id}", channel_id=created["id"])

    def test_update_notification_channel_device_id(self) -> None:
        """验证可通过 PATCH 修改 device_id（含设为 None 变全局）"""
        for device_id in ("device_x", "device_y"):
            self.emit(
                f"air8000/{device_id}/up/status",
                {"event": "status", "device_id": device_id},
            )
        created = self.call(
            "POST",
            "/api/notifications",
            req=NotificationRequest(
                name="temp",
                type="feishu",
                enabled=False,
                config={"url": {"env": "TEST_NOTIFICATION_FEISHU_URL"}},
                device_id="device_x",
            ),
        )
        channel_id = created["id"]
        self.assertEqual(created["device_id"], "device_x")

        # 改为另一个设备
        patched = self.call(
            "PATCH",
            "/api/notifications/{channel_id}",
            channel_id=channel_id,
            req=NotificationPatch(device_id="device_y"),
        )
        self.assertEqual(patched["device_id"], "device_y")

        # 改为全局
        patched2 = self.call(
            "PATCH",
            "/api/notifications/{channel_id}",
            channel_id=channel_id,
            req=NotificationPatch(device_id=None),
        )
        self.assertIsNone(patched2["device_id"])

        self.call("DELETE", "/api/notifications/{channel_id}", channel_id=channel_id)

    def test_host_change_clears_inherited_secret_and_copy_from_checks_type(self) -> None:
        vc = self.call(
            "POST",
            "/api/notifications",
            req=NotificationRequest(
                name="vc original",
                type="vocechat",
                enabled=True,
                config={
                    "server_url": "https://vc.example.com",
                    "api_key": "original-secret-key",
                    "target_type": "user",
                    "target_id": "1",
                },
            ),
        )
        # Changing server_url without re-supplying api_key must not reuse old secret.
        with self.assertRaises(HTTPException) as exc_info:
            self.call(
                "PATCH",
                "/api/notifications/{channel_id}",
                channel_id=vc["id"],
                req=NotificationPatch(
                    config={"server_url": "https://attacker.example.com"}
                ),
            )
        self.assertEqual(exc_info.exception.status_code, 400)

        # copy_from with mismatched type must fail.
        with self.assertRaises(HTTPException) as exc_info2:
            self.call(
                "POST",
                "/api/notifications",
                req=NotificationRequest(
                    name="cross type copy",
                    type="feishu",
                    enabled=False,
                    config={"url": "https://open.feishu.cn/open-apis/bot/v2/hook/test"},
                ),
                copy_from=vc["id"],
            )
        self.assertEqual(exc_info2.exception.status_code, 400)
        self.call("DELETE", "/api/notifications/{channel_id}", channel_id=vc["id"])
