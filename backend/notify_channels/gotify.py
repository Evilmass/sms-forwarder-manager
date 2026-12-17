"""Gotify 渠道：application/x-www-form-urlencoded 表单推送。"""

from __future__ import annotations

from typing import Any

from . import register
from ._common import check_response


@register("gotify")
def send(
    manager: Any,
    config: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
) -> None:
    url = config.get("url") or config.get("webhook")
    if not url:
        return
    body = {
        "title": f"{manager._device_label(payload)} {event_type}",
        "message": manager._text(event_type, payload),
        "priority": int(config.get("priority", 5)),
    }
    check_response(manager._post_form(url, body, config.get("headers") or {}), "gotify")
