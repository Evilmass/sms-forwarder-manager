"""SMTP 邮件渠道：直接通过 SMTP 服务器发送邮件。"""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from typing import Any

from . import register


def _sanitize_header(value: str) -> str:
    return " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())


def smtp_subject(
    manager: Any,
    event_type: str,
    payload: dict[str, Any],
    custom_subject: str | None = None,
) -> str:
    """生成 SMTP 邮件主题，与设备端 build_smtp_subject 对齐。

    自定义主题（非空字符串）优先；否则使用中文事件标签，
    SMS 事件附加发送方号码。
    """
    if custom_subject:
        return _sanitize_header(custom_subject)
    labels = {
        "boot": "设备启动通知",
        "sms_received": "收到新短信",
        "sms_sent": "已发送短信",
        "device_error": "设备错误通知",
    }
    label = labels.get(event_type, event_type)
    subject = f"{manager._device_label(payload)} {label}"
    if payload.get("sender"):
        subject += f" | {payload['sender']}"
    return _sanitize_header(subject)


@register("smtp")
def send(
    manager: Any,
    config: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
) -> None:
    from ..notifications import validate_outbound_host

    host = config.get("host")
    # 兼容设备端 mail_to / mail_from 键名
    to_addr = config.get("to") or config.get("mail_to")
    from_addr = config.get("from") or config.get("mail_from") or config.get("username")
    if not host or not to_addr or not from_addr:
        return
    port = int(config.get("port", 587))
    safe_host = validate_outbound_host(str(host), port=port, resolve_dns=True)
    msg = EmailMessage()
    msg["From"] = _sanitize_header(str(from_addr))
    msg["To"] = _sanitize_header(str(to_addr))
    msg["Subject"] = smtp_subject(manager, event_type, payload, config.get("subject"))
    msg.set_content(manager._text(event_type, payload))
    # 显式 SSL 开关：ssl / tls_enable（兼容设备端键名）
    use_ssl = config.get("ssl", config.get("tls_enable"))
    if use_ssl is not None:
        use_ssl = bool(use_ssl)
    else:
        # 未显式指定时，端口 465 自动使用 SSL
        use_ssl = port == 465

    tls_context = ssl.create_default_context()
    if use_ssl:
        with smtplib.SMTP_SSL(safe_host, port, timeout=10, context=tls_context) as smtp:
            if config.get("username") and config.get("password"):
                smtp.login(config["username"], config["password"])
            if smtp.send_message(msg):
                raise RuntimeError("SMTP rejected one or more recipients")
    else:
        with smtplib.SMTP(safe_host, port, timeout=10) as smtp:
            if config.get("starttls", True):
                smtp.starttls(context=tls_context)
            if config.get("username") and config.get("password"):
                smtp.login(config["username"], config["password"])
            if smtp.send_message(msg):
                raise RuntimeError("SMTP rejected one or more recipients")
