"""钉钉 / 企业微信群机器人 Webhook 渠道。

两者使用相同的 msgtype + text.content 消息格式，共用一个发送实现。
"""

from __future__ import annotations

import json
from typing import Any

from . import register
from ._common import body_log_preview, check_response, print


def _send_group_bot(
    manager: Any,
    type_: str,
    config: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
) -> None:
    url = config.get("url") or config.get("webhook")
    if not url:
        return
    text = manager._text(event_type, payload)
    body = {
        "msgtype": "text",
        "text": {"content": text},
    }
    print(f"[{type_}] POST {url} body={body_log_preview(json.dumps(body, ensure_ascii=False))}")
    check_response(manager._post_json(url, body), type_)


@register("dingding")
def send_dingding(
    manager: Any,
    config: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
) -> None:
    _send_group_bot(manager, "dingding", config, event_type, payload)


@register("wecom")
def send_wecom(
    manager: Any,
    config: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
) -> None:
    _send_group_bot(manager, "wecom", config, event_type, payload)
