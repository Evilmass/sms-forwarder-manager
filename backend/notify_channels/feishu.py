"""飞书机器人 Webhook 渠道：msg_type + content.text 格式。"""

from __future__ import annotations

import json
from typing import Any

from . import register
from ._common import body_log_preview, check_response, print


@register("feishu")
def send(
    manager: Any,
    config: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
) -> None:
    url = config.get("url") or config.get("webhook")
    if not url:
        return
    text = manager._text(event_type, payload)
    body = {
        "msg_type": "text",
        "content": {"text": text},
    }
    print(f"[feishu] POST {url} body={body_log_preview(json.dumps(body, ensure_ascii=False))}")
    check_response(manager._post_json(url, body), "feishu")
