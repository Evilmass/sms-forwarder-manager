"""HTTP helpers shared by the API routers (pagination, filters, secrets, export)."""

from __future__ import annotations

import json
from datetime import datetime
from ipaddress import ip_address, ip_network
from typing import Any

from fastapi import HTTPException, Request
from pydantic import BaseModel

from .auth import create_auth_token
from .config import Settings
from .db import ASIA_SHANGHAI


def token_response(
    username: str, settings: Settings, auth_disabled: bool = False
) -> dict[str, Any]:
    token = create_auth_token(
        username=username,
        secret=settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
        expires_minutes=settings.jwt_expire_minutes,
    )
    result: dict[str, Any] = {
        "ok": True,
        "auth_token": token,
        "token_type": "bearer",
        "expires_in": settings.jwt_expire_minutes * 60,
    }
    if auth_disabled:
        result["auth_disabled"] = True
    return result


def get_client_ip(
    request: Request, trusted_proxies: tuple[str, ...] = ()
) -> str:
    peer = request.client.host if request.client else "unknown"
    trusted_proxy = False
    try:
        peer_ip = ip_address(peer)
    except ValueError:
        peer_ip = None
    if peer_ip is not None:
        if trusted_proxies:
            for entry in trusted_proxies:
                try:
                    if peer_ip in ip_network(entry, strict=False):
                        trusted_proxy = True
                        break
                except ValueError:
                    continue
        else:
            trusted_proxy = peer_ip.is_loopback
    if trusted_proxy:
        real_ip = request.headers.get("X-Real-IP", "").strip()
        if real_ip:
            try:
                return str(ip_address(real_ip))
            except ValueError:
                pass
    return peer


def model_dump(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(exclude_unset=True)


def pagination(page: int, page_size: int) -> tuple[int, int]:
    try:
        page = int(page)
        page_size = int(page_size)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="invalid pagination") from exc
    if page < 1 or page_size < 1 or page_size > 200:
        raise HTTPException(
            status_code=422, detail="page must be >= 1 and page_size must be 1-200"
        )
    return page, page_size


def page_response(
    items: list[dict[str, Any]], total: int, page: int, page_size: int
) -> dict[str, Any]:
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def time_filter(value: str | None) -> str | None:
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid time: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ASIA_SHANGHAI)
    return parsed.astimezone(ASIA_SHANGHAI).replace(microsecond=0).isoformat()


def json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def redact_runtime_secret(value: Any, secret: str) -> Any:
    if isinstance(value, dict):
        return {
            key: (
                "***"
                if str(key).lower() in {"auth", "command_token"}
                else redact_runtime_secret(child, secret)
            )
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [redact_runtime_secret(item, secret) for item in value]
    if isinstance(value, str) and secret:
        return value.replace(secret, "***")
    return value


def dataset(value: str) -> str:
    normalized = value.strip().lower()
    if normalized not in {"sms"}:
        raise HTTPException(status_code=404, detail="dataset must be sms")
    return normalized


_RECORD_FILTER_KEYS = {
    "device_id",
    "start_time",
    "end_time",
    "phone",
    "carrier",
    "status",
    "content",
}


def record_filters(dataset_name: str, values: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in values.items()
        if key in _RECORD_FILTER_KEYS and value not in (None, "")
    }
