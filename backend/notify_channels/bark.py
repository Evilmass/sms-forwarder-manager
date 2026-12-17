"""Bark 渠道：POST ``{endpoint}/push`` JSON 负载，避免将密钥和短信正文暴露在 URL 路径中。"""

from __future__ import annotations

from typing import Any

from . import register
from ._common import check_response


@register("bark")
def send(
    manager: Any,
    config: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
) -> None:
    endpoint = str(config.get("endpoint") or "https://api.day.app").rstrip("/")
    key = config.get("key")
    if not key:
        return
    body = {
        "device_key": str(key),
        "title": f"{manager._device_label(payload)} {event_type}",
        "body": manager._text(event_type, payload),
    }
    check_response(manager._post_json(f"{endpoint}/push", body), "bark")
