"""Telegram Bot 渠道：sendMessage API。"""

from __future__ import annotations

import json
from typing import Any

from . import register
from ._common import body_log_preview, check_response, print


@register("telegram")
def send(
    manager: Any,
    config: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
) -> None:
    token = config.get("bot_token")
    chat_id = config.get("chat_id")
    if not token or not chat_id:
        return
    # 自动修正 chat_id：公开频道/群组用户名需带 @ 前缀
    chat_id_str = str(chat_id)
    if (
        not chat_id_str.startswith("@")
        and not chat_id_str.startswith("-")
        and not chat_id_str.lstrip("-").isdigit()
    ):
        chat_id_str = "@" + chat_id_str
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = {"chat_id": chat_id_str, "text": manager._text(event_type, payload)}
    print(f"[telegram] POST {url} body={body_log_preview(json.dumps(body, ensure_ascii=False))}")
    check_response(manager._post_json(url, body), "telegram")
