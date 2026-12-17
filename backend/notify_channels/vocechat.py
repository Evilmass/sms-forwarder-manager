"""VoceChat 渠道（参考 https://doc.voce.chat/bot/bot-and-webhook）。

config 字段（与设备端 util_notify_channels.lua 对齐）:
  - server_url 或 server: VoceChat 实例地址，如 https://vocechat.example.com
  - api_key:    Bot API Key（webhook 格式，由 VoceChat 后台生成）
  - target_type: "user" 或 "group"（不区分大小写）
  - target_id:  用户 uid 或频道 gid
  - content_type: 可选，"text/markdown"（默认）或 "text/plain"
"""

from __future__ import annotations

import datetime
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from ..db import ASIA_SHANGHAI
from . import register
from ._common import (
    body_log_preview,
    check_response,
    http_detail_for_log,
    print,
    response_log_preview,
)


@register("vocechat")
def send(
    manager: Any,
    config: dict[str, Any],
    event_type: str,
    payload: dict[str, Any],
) -> None:
    from ..notifications import HttpRequestError, validate_outbound_url

    # 兼容 server 与 server_url 两种键名
    server_url = (config.get("server_url") or config.get("server") or "").rstrip("/")
    api_key = config.get("api_key") or ""
    target_type = (config.get("target_type") or "user").strip().lower()
    target_id = config.get("target_id")
    content_type = (config.get("content_type") or "text/markdown").strip()

    if not server_url or not api_key or target_id in (None, ""):
        print(
            f"notification vocechat skipped: incomplete config "
            f"(server_url={server_url}, "
            f"api_key={api_key}, "
            f"target_id={target_id})"
        )
        raise ValueError("vocechat: incomplete config")

    if target_type not in ("user", "group"):
        print(
            f"notification vocechat: unknown target_type={target_type}, fallback to user"
        )
        target_type = "user"

    if content_type not in ("text/plain", "text/markdown"):
        print(
            f"notification vocechat: unknown content_type={content_type}, fallback to text/markdown"
        )
        content_type = "text/markdown"

    target_id_str = str(target_id).strip()
    if any(ch in target_id_str for ch in ("/", "\\", "?", "#", "\r", "\n")) or ".." in target_id_str:
        raise ValueError("vocechat: invalid target_id")

    endpoint = "send_to_group" if target_type == "group" else "send_to_user"
    url = validate_outbound_url(
        f"{server_url}/api/bot/{endpoint}/{urllib.parse.quote(target_id_str, safe='')}",
        resolve_dns=False,
    )

    if content_type == "text/markdown":
        body = manager._text_markdown(event_type, payload)
    else:
        body = manager._text(event_type, payload)

    data = body.encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    manager._add_http_headers(
        req,
        {"X-API-Key": api_key, "Referer": server_url + "/"},
        content_type=content_type,
    )

    now_str = datetime.datetime.now(ASIA_SHANGHAI).strftime("%Y-%m-%d %H:%M:%S")
    print(
        f"[vocechat] {now_str} POST event={event_type} {url}\n"
        f"  Content-Type: {content_type}\n"
        f"  X-API-Key: {api_key}\n"
        f"  body: {body_log_preview(body)}"
    )

    try:
        with manager._open_url(req, timeout=10) as resp:
            resp_body = resp.read()
            print(
                f"[vocechat] response status={resp.status} "
                f"body={response_log_preview(resp_body.decode('utf-8', errors='replace'))}"
            )
            check_response(resp_body, "vocechat")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            err_body = exc.read()
            if err_body:
                detail = (
                    f" | response: {err_body.decode('utf-8', errors='replace')[:500]}"
                )
        except Exception:
            pass
        print(
            f"[vocechat] HTTPError code={exc.code} reason={exc.reason}"
            f"{http_detail_for_log(detail)}"
        )
        raise HttpRequestError(
            exc.code, str(exc.reason), detail.removeprefix(" | response: ")
        ) from exc
    except Exception as exc:
        print(f"[vocechat] unexpected error: {exc}")
        raise
