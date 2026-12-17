from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

from backend.notifications import (
    SUPPORTED_NOTIFICATION_TYPES,
    NotificationConfigError,
    NotificationDeliveryError,
    NotificationManager,
    _redact_log_text,
    apply_notification_defaults,
    configure_notification_security,
    notification_channel_accepts_event,
    notification_default_fields,
    prepare_notification_config,
    present_notification_config,
    redact_notification_log_value,
    resolve_notification_config,
    validate_notification_channel_ready,
)
from backend.tests.helpers import TEST_NOTIFICATION_KEY


class NotificationConfigSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        configure_notification_security(TEST_NOTIFICATION_KEY, {})

    def test_all_existing_channel_types_remain_supported(self) -> None:
        self.assertEqual(
            SUPPORTED_NOTIFICATION_TYPES,
            {
                "feishu",
                "dingding",
                "wecom",
                "gotify",
                "telegram",
                "bark",
                "smtp",
                "vocechat",
            },
        )

    def test_plaintext_secret_fields_are_encrypted(self) -> None:
        cases = (
            ("feishu", {"url": "https://hooks.invalid/capability"}, "url"),
            (
                "telegram",
                {"bot_token": "literal-placeholder", "chat_id": "123"},
                "bot_token",
            ),
            (
                "smtp",
                {
                    "host": "smtp.invalid",
                    "to": "to@example.invalid",
                    "username": "from@example.invalid",
                    "password": "literal-placeholder",
                },
                "password",
            ),
            (
                "vocechat",
                {
                    "server_url": "https://vocechat.invalid",
                    "api_key": "literal-placeholder",
                    "target_id": "1",
                },
                "api_key",
            ),
        )
        for channel_type, config, secret_field in cases:
            with self.subTest(channel_type=channel_type):
                prepared = prepare_notification_config(channel_type, config)
                serialized = json.dumps(prepared)
                self.assertNotIn("literal-placeholder", serialized)
                self.assertNotIn("hooks.invalid", serialized)
                resolved = resolve_notification_config(channel_type, prepared)
                self.assertEqual(
                    resolved[secret_field],
                    config[secret_field],
                )

    def test_url_with_embedded_credentials_requires_env_reference(self) -> None:
        with self.assertRaisesRegex(NotificationConfigError, "environment reference"):
            prepare_notification_config(
                "vocechat",
                {
                    "server_url": "https://vc.invalid/?token=literal-placeholder",
                    "api_key": {"env": "VOCECHAT_API_KEY"},
                    "target_id": "1",
                },
            )

    def test_environment_is_resolved_only_for_send(self) -> None:
        stored = {
            "bot_token": {"env": "NOTIFY_TELEGRAM_TOKEN"},
            "chat_id": "12345",
        }
        prepared = prepare_notification_config("telegram", stored)
        self.assertEqual(prepared, stored)

        resolved = resolve_notification_config(
            "telegram",
            stored,
            environ={"NOTIFY_TELEGRAM_TOKEN": "runtime-placeholder"},
        )
        self.assertEqual(resolved["bot_token"], "runtime-placeholder")
        self.assertEqual(stored["bot_token"], {"env": "NOTIFY_TELEGRAM_TOKEN"})

    def test_enabling_or_testing_rejects_missing_environment_value(self) -> None:
        config = {
            "bot_token": {"env": "NOTIFY_TELEGRAM_TOKEN"},
            "chat_id": "12345",
        }
        with self.assertRaisesRegex(NotificationConfigError, "NOTIFY_TELEGRAM_TOKEN"):
            prepare_notification_config("telegram", config, enabled=True, environ={})
        with self.assertRaises(NotificationConfigError):
            validate_notification_channel_ready("telegram", config, environ={})

    def test_presentation_returns_mask_and_configured_flag_only(self) -> None:
        presented = present_notification_config(
            "telegram",
            {
                "bot_token": {"env": "NOTIFY_TELEGRAM_TOKEN"},
                "chat_id": "12345",
            },
            environ={"NOTIFY_TELEGRAM_TOKEN": "runtime-placeholder"},
        )
        self.assertEqual(
            presented["bot_token"],
            {"configured": True, "masked": "runt****lder"},
        )
        self.assertNotIn("runtime-placeholder", json.dumps(presented))

    def test_log_redaction_handles_python_dict_and_json_forms(self) -> None:
        with patch.dict(os.environ, {"LOG_SENSITIVE_VALUES": "false"}, clear=False):
            python_repr = _redact_log_text(
                "config={'api_key': 'literal-placeholder', "
                "'url': 'https://hooks.invalid/private/path'}"
            )
            json_repr = _redact_log_text(
                '{"password":"literal-placeholder","token":"literal-placeholder"}'
            )
            nested = redact_notification_log_value(
                {
                    "headers": {"Authorization": "literal-placeholder"},
                    "api_key": "literal-placeholder",
                }
            )
        self.assertNotIn("literal-placeholder", python_repr)
        self.assertNotIn("/private/path", python_repr)
        self.assertNotIn("literal-placeholder", json_repr)
        self.assertEqual(nested["api_key"], "***")
        self.assertEqual(nested["headers"]["Authorization"], "***")

    def test_delivery_error_returned_to_api_is_unconditionally_redacted(self) -> None:
        manager = NotificationManager(object())
        manager._send_one = lambda *_args: (_ for _ in ()).throw(
            RuntimeError("request failed at https://hooks.invalid/private/path?token=x")
        )
        channel = {
            "type": "feishu",
            "config_json": json.dumps(
                prepare_notification_config(
                    "feishu", {"url": "https://example.invalid"}
                )
            ),
        }
        with patch.dict(os.environ, {"LOG_SENSITIVE_VALUES": "true"}, clear=False):
            with self.assertRaises(NotificationDeliveryError) as raised:
                manager.send_to_channel(
                    channel,
                    "test",
                    {"device_id": "system"},
                )
        message = str(raised.exception)
        self.assertNotIn("private/path", message)
        self.assertNotIn("token=x", message)


class NotificationSubscriptionTests(unittest.TestCase):
    def setUp(self) -> None:
        configure_notification_security(
            TEST_NOTIFICATION_KEY,
            {"NOTIFY_TELEGRAM_TOKEN": "runtime-placeholder"},
        )

    def test_empty_or_missing_subscription_keeps_legacy_all_events_behavior(
        self,
    ) -> None:
        self.assertTrue(notification_channel_accepts_event({}, "sms_received"))
        self.assertTrue(
            notification_channel_accepts_event(
                {"events_json": "[]"}, "scheduled_sms_failed"
            )
        )

    def test_subscription_filters_events(self) -> None:
        channel = {"events_json": '["sms_received", "device_error"]'}
        self.assertTrue(notification_channel_accepts_event(channel, "sms_received"))
        self.assertFalse(notification_channel_accepts_event(channel, "sms_sent"))

    def test_manager_resolves_env_and_skips_unsubscribed_channel(self) -> None:
        class StubDatabase:
            def list_notification_channels_for_device(self, device_id):
                return [
                    {
                        "id": 1,
                        "type": "telegram",
                        "enabled": 1,
                        "events_json": '["sms_received"]',
                        "config_json": json.dumps(
                            {
                                "bot_token": {"env": "NOTIFY_TELEGRAM_TOKEN"},
                                "chat_id": "12345",
                            }
                        ),
                    }
                ]

        manager = NotificationManager(StubDatabase())
        sends = []
        manager._send_one = lambda type_, config, event, payload: sends.append(
            (type_, config, event, payload)
        )

        with patch.dict(
            os.environ,
            {"NOTIFY_TELEGRAM_TOKEN": "runtime-placeholder"},
            clear=False,
        ):
            manager.send("sms_sent", {"device_id": "device-a"})
            manager.send("sms_received", {"device_id": "device-a"})

        self.assertEqual(len(sends), 1)
        self.assertEqual(sends[0][1]["bot_token"], "runtime-placeholder")


class OutboundSecurityAndRedactionTests(unittest.TestCase):
    def setUp(self) -> None:
        configure_notification_security(
            TEST_NOTIFICATION_KEY, {}, allow_private_urls=False, log_sensitive_values=False
        )

    def test_non_http_and_private_urls_are_blocked_by_default(self) -> None:
        from backend.notifications import validate_outbound_url

        for bad_url in (
            "file:///etc/passwd",
            "ftp://example.com/file",
            "http://127.0.0.1:8080/hook",
            "http://localhost:8080/hook",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.5:8080/hook",
            "http://[::ffff:127.0.0.1]/hook",
            "http://metadata.google.internal/computeMetadata/v1/",
        ):
            with self.subTest(url=bad_url), self.assertRaises(NotificationConfigError):
                validate_outbound_url(bad_url, resolve_dns=False)

    def test_private_lan_url_allowed_only_when_opted_in_while_metadata_and_file_stay_blocked(
        self,
    ) -> None:
        from backend.notifications import validate_outbound_url

        with patch.dict(os.environ, {"NOTIFY_ALLOW_PRIVATE_URLS": "true"}, clear=False):
            self.assertEqual(
                validate_outbound_url("http://192.168.1.50:3000/api", resolve_dns=False),
                "http://192.168.1.50:3000/api",
            )
            with self.assertRaises(NotificationConfigError):
                validate_outbound_url("file:///etc/passwd", resolve_dns=False)
            with self.assertRaises(NotificationConfigError):
                validate_outbound_url(
                    "http://169.254.169.254/latest/meta-data/", resolve_dns=False
                )

    def test_redirect_handler_blocks_ssrf_redirect_to_metadata(self) -> None:
        import urllib.request
        from backend.notifications import _SafeRedirectHandler

        handler = _SafeRedirectHandler()
        req = urllib.request.Request("https://hooks.example.com/notify")
        with self.assertRaises(NotificationConfigError):
            handler.redirect_request(
                req, None, 302, "Found", {}, "http://169.254.169.254/latest/meta-data/"
            )

    def test_url_mask_and_log_redaction_strip_embedded_userinfo(self) -> None:
        from backend.notifications import mask_notification_secret

        masked = mask_notification_secret("https://admin:SuperSecret@gotify.example.com/msg")
        self.assertNotIn("SuperSecret", masked)
        self.assertNotIn("admin:", masked)
        with patch.dict(os.environ, {"LOG_SENSITIVE_VALUES": "false"}, clear=False):
            redacted = _redact_log_text(
                "POST https://admin:SuperSecret@gotify.example.com/msg"
            )
        self.assertNotIn("SuperSecret", redacted)
        self.assertNotIn("admin:", redacted)

    def test_smtp_passes_verified_ssl_context(self) -> None:
        import smtplib
        import ssl
        from backend.notify_channels import smtp as smtp_mod

        captured = {}

        class DummySMTP:
            def __init__(self, host, port, timeout=None, context=None):
                captured["host"] = host
                captured["context"] = context

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def starttls(self, *, context=None):
                captured["starttls_context"] = context

            def login(self, _u, _p):
                pass

            def send_message(self, _msg):
                return {}

        manager = NotificationManager(object())
        with (
            patch("backend.notifications.validate_outbound_host", return_value="smtp.example.com"),
            patch.object(smtplib, "SMTP_SSL", DummySMTP),
        ):
            smtp_mod.send(
                manager,
                {
                    "host": "smtp.example.com",
                    "port": 465,
                    "username": "u@example.com",
                    "password": "p",
                    "to": "to@example.com",
                },
                "sms_received",
                {"sender": "10086\r\nBcc: evil@example.com", "content": "hi", "direction": "inbound"},
            )
        ctx = captured["context"]
        self.assertIsInstance(ctx, ssl.SSLContext)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)

    def test_bark_uses_post_json_instead_of_get_url(self) -> None:
        from backend.notify_channels import bark as bark_mod

        calls = []
        manager = NotificationManager(object())
        manager._post_json = lambda url, body, headers=None: (
            calls.append((url, body)) or b'{"code":200}'
        )
        bark_mod.send(
            manager,
            {"endpoint": "https://api.day.app", "key": "secret-bark-key"},
            "sms_received",
            {"direction": "inbound", "sender": "10086", "receiver": "13800000000", "content": "OTP 123456"},
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "https://api.day.app/push")
        self.assertNotIn("secret-bark-key", calls[0][0])
        self.assertEqual(calls[0][1]["device_key"], "secret-bark-key")

    def test_vocechat_raises_http_request_error_on_http_failure(self) -> None:
        import io
        import urllib.error
        from backend.notifications import HttpRequestError
        from backend.notify_channels import vocechat as vc_mod

        manager = NotificationManager(object())
        http_err = urllib.error.HTTPError(
            "https://vc.example.com/api/bot/send_to_user/1",
            401,
            "Unauthorized",
            {},
            io.BytesIO(b"bad key"),
        )
        manager._open_url = lambda *_a, **_kw: (_ for _ in ()).throw(http_err)
        with self.assertRaises(HttpRequestError):
            vc_mod.send(
                manager,
                {"server_url": "https://vc.example.com", "api_key": "k", "target_id": "1"},
                "test",
                {"message": "hi"},
            )


if __name__ == "__main__":
    unittest.main()
