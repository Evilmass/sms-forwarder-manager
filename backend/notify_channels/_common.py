"""渠道模块共享辅助。

通过延迟绑定访问 notifications 模块的日志工具，避免包初始化时的循环导入。
"""

from __future__ import annotations

import json
from typing import Any


def check_response(raw: bytes, channel: str) -> None:
    """HTTP 2xx is insufficient for APIs that return a business status."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        raise _notifications().NotificationDeliveryError(
            f"{channel}: invalid JSON response"
        ) from None
    if channel == "vocechat" and type(data) is int:
        return  # 官方 bot API 返回 JSON 消息 ID。
    if not isinstance(data, dict):
        raise _notifications().NotificationDeliveryError(
            f"{channel}: invalid response object"
        )
    success = {
        "feishu": data.get("code", data.get("StatusCode")) == 0,
        "dingding": data.get("errcode") == 0,
        "wecom": data.get("errcode") == 0,
        "telegram": data.get("ok") is True,
        "bark": data.get("code") == 200,
        "gotify": isinstance(data.get("id"), int) and not data.get("error"),
        "vocechat": data.get("code") == 0 and not data.get("error"),
    }.get(channel, False)
    if not success:
        detail = (
            data.get("msg")
            or data.get("errmsg")
            or data.get("description")
            or data.get("error")
            or str(data)
        )
        raise _notifications().NotificationDeliveryError(f"{channel}: {detail}")


def _notifications():
    from .. import notifications

    return notifications


def print(*args: Any, **kwargs: Any) -> None:  # noqa: A001 - module-local log bridge
    _notifications().print(*args, **kwargs)


def response_log_preview(value: str, limit: int = 300) -> str:
    return _notifications()._response_log_preview(value, limit)


def http_detail_for_log(detail: str) -> str:
    return _notifications()._http_detail_for_log(detail)


def body_log_preview(value: str) -> str:
    return _notifications()._body_log_preview(value)
