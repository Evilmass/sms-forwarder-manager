from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import socket
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from cryptography.fernet import Fernet, InvalidToken

from .db import ASIA_SHANGHAI
from .notify_channels import get_sender, register_all

if TYPE_CHECKING:
    from .db import Database

logger = logging.getLogger(__name__)


SUPPORTED_NOTIFICATION_TYPES = frozenset(
    {
        "feishu",
        "dingding",
        "wecom",
        "gotify",
        "telegram",
        "bark",
        "smtp",
        "vocechat",
    }
)

SUPPORTED_NOTIFICATION_EVENTS = frozenset(
    {
        "sms_received",
        "sms_sent",
        "device_error",
        "device_offline",
        "device_online",
        "scheduled_sms_failed",
        "test",
    }
)

# These fields are credentials, capability URLs, or values that commonly carry
# credentials. Literal API input is encrypted before it reaches SQLite.
_SENSITIVE_CONFIG_KEYS = frozenset(
    {
        "api",
        "api_key",
        "access_token",
        "authorization",
        "bot_token",
        "client_secret",
        "credential",
        "credentials",
        "auth",
        "key",
        "pass",
        "passwd",
        "password",
        "private_key",
        "pwd",
        "push_key",
        "pushkey",
        "secret",
        "token",
        "url",
        "x-api-key",
    }
)
_SENSITIVE_QUERY_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "apikey",
        "auth",
        "key",
        "password",
        "secret",
        "signature",
        "sig",
        "token",
    }
)
_LOG_SENSITIVE_CONFIG_KEYS = _SENSITIVE_CONFIG_KEYS
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CANONICAL_NOTIFICATION_ENV_NAMES: dict[str, dict[str, str]] = {
    "feishu": {"url": "NOTIFY_FEISHU_WEBHOOK_URL"},
    "dingding": {"url": "NOTIFY_DINGDING_WEBHOOK_URL"},
    "wecom": {"url": "NOTIFY_WECOM_WEBHOOK_URL"},
    "gotify": {
        "url": "NOTIFY_GOTIFY_URL",
        "priority": "NOTIFY_GOTIFY_PRIORITY",
    },
    "telegram": {
        "bot_token": "NOTIFY_TELEGRAM_BOT_TOKEN",
        "chat_id": "NOTIFY_TELEGRAM_CHAT_ID",
    },
    "bark": {
        "key": "NOTIFY_BARK_KEY",
        "endpoint": "NOTIFY_BARK_ENDPOINT",
    },
    "vocechat": {
        "server_url": "NOTIFY_VOCECHAT_SERVER_URL",
        "api_key": "NOTIFY_VOCECHAT_API_KEY",
        "target_type": "NOTIFY_VOCECHAT_TARGET_TYPE",
        "target_id": "NOTIFY_VOCECHAT_TARGET_ID",
    },
    "smtp": {
        "host": "NOTIFY_SMTP_HOST",
        "port": "NOTIFY_SMTP_PORT",
        "username": "NOTIFY_SMTP_USERNAME",
        "password": "NOTIFY_SMTP_PASSWORD",
        "from": "NOTIFY_SMTP_FROM",
        "to": "NOTIFY_SMTP_TO",
        "ssl": "NOTIFY_SMTP_SSL",
        "starttls": "NOTIFY_SMTP_STARTTLS",
    },
}
_INTEGER_DEFAULT_FIELDS = {
    ("gotify", "priority"),
    ("smtp", "port"),
}
_BOOLEAN_DEFAULT_FIELDS = {
    ("smtp", "ssl"),
    ("smtp", "starttls"),
}
_ENCRYPTED_VALUE_KEY = "$encrypted"
_ENCRYPTED_VALUE_PREFIX = "fernet:v1:"
_notification_fernet: Fernet | None = None
_notification_environment: dict[str, str] = {}
_allow_private_urls: bool = False
_configured_log_sensitive_values: bool | None = None
_BLOCKED_METADATA_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
)
_BLOCKED_LOCAL_HOSTS = frozenset({"localhost", "localhost.localdomain"})


class NotificationConfigError(ValueError):
    """A notification channel configuration violates the secret boundary."""


class NotificationDeliveryError(RuntimeError):
    """A safe-to-return notification delivery failure."""


def configure_notification_security(
    encryption_key: str,
    defaults: Mapping[str, str] | None = None,
    *,
    allow_private_urls: bool = False,
    log_sensitive_values: bool | None = None,
) -> None:
    """Configure the process-wide notification cipher and environment snapshot."""

    global _notification_fernet, _notification_environment
    global _allow_private_urls, _configured_log_sensitive_values
    normalized_key = str(encryption_key or "").strip()
    if normalized_key:
        try:
            _notification_fernet = Fernet(normalized_key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise NotificationConfigError(
                "NOTIFICATION_ENCRYPTION_KEY is invalid"
            ) from exc
    else:
        _notification_fernet = None
    _notification_environment = {
        str(key): str(value) for key, value in (defaults or {}).items()
    }
    _allow_private_urls = bool(allow_private_urls)
    _configured_log_sensitive_values = log_sensitive_values


def _private_urls_allowed(override: bool | None = None) -> bool:
    if override is not None:
        return bool(override)
    env_val = os.getenv("NOTIFY_ALLOW_PRIVATE_URLS")
    if env_val is not None:
        return env_val.strip().lower() in {"1", "true", "yes", "on"}
    return _allow_private_urls


def _safe_netloc(parsed: urllib.parse.SplitResult) -> str:
    """Return host[:port] without embedded userinfo credentials."""
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        port = None
    return f"{host}:{port}" if port is not None else host


def _check_ip_allowed(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_private: bool,
) -> None:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_link_local:
        raise NotificationConfigError(
            "notification target address is not allowed (link-local/metadata/unspecified)"
        )
    if not allow_private and (
        ip_obj.is_loopback or ip_obj.is_private or ip_obj.is_reserved
    ):
        raise NotificationConfigError(
            "notification target private or loopback address is blocked; "
            "set NOTIFY_ALLOW_PRIVATE_URLS=true only for trusted LAN services"
        )


def validate_outbound_host(
    host: str,
    *,
    port: int | None = None,
    resolve_dns: bool = False,
    allow_private: bool | None = None,
) -> str:
    """Validate an outbound host (used by HTTP URLs and SMTP)."""
    hostname = str(host or "").strip()
    if not hostname or any(ch.isspace() or ord(ch) < 32 for ch in hostname):
        raise NotificationConfigError("notification host is invalid")
    allow_priv = _private_urls_allowed(allow_private)
    lowered = hostname.rstrip(".").lower()
    if lowered in _BLOCKED_METADATA_HOSTS:
        raise NotificationConfigError("notification target metadata host is blocked")
    if not allow_priv and (
        lowered in _BLOCKED_LOCAL_HOSTS or lowered.endswith(".localhost")
    ):
        raise NotificationConfigError(
            "notification target loopback host is blocked; "
            "set NOTIFY_ALLOW_PRIVATE_URLS=true only for trusted LAN services"
        )
    bare = hostname[1:-1] if hostname.startswith("[") and hostname.endswith("]") else hostname
    try:
        literal_ip = ipaddress.ip_address(bare)
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        _check_ip_allowed(literal_ip, allow_private=allow_priv)
    elif resolve_dns:
        try:
            infos = socket.getaddrinfo(
                bare,
                port or 443,
                type=socket.SOCK_STREAM,
            )
        except socket.gaierror as exc:
            raise NotificationDeliveryError(
                f"DNS resolution failed for notification host ({exc.__class__.__name__})"
            ) from exc
        if not infos:
            raise NotificationDeliveryError("DNS resolution returned no addresses")
        for info in infos:
            addr_text = str(info[4][0]).split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(addr_text)
            except ValueError as exc:
                raise NotificationConfigError("invalid resolved IP address") from exc
            _check_ip_allowed(resolved_ip, allow_private=allow_priv)
    return hostname


def validate_outbound_url(
    url: str,
    *,
    resolve_dns: bool = False,
    allow_private: bool | None = None,
) -> str:
    """Ensure notification URLs strictly use http/https and obey SSRF policy."""
    if not isinstance(url, str) or not url.strip():
        raise NotificationConfigError("notification URL must be a non-empty string")
    raw = url.strip()
    if any(ch in raw for ch in ("\r", "\n", "\x00")):
        raise NotificationConfigError("notification URL contains illegal control characters")
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError as exc:
        raise NotificationConfigError("notification URL is malformed") from exc
    if parsed.scheme.lower() not in {"http", "https"}:
        raise NotificationConfigError("notification URL must use http or https")
    if not parsed.hostname:
        raise NotificationConfigError("notification URL must include a valid host")
    try:
        port = parsed.port
    except ValueError as exc:
        raise NotificationConfigError("notification URL has an invalid port") from exc
    validate_outbound_host(
        parsed.hostname,
        port=port or (443 if parsed.scheme.lower() == "https" else 80),
        resolve_dns=resolve_dns,
        allow_private=allow_private,
    )
    return raw


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved_url = urllib.parse.urljoin(req.full_url, newurl)
        validate_outbound_url(resolved_url, resolve_dns=True)
        return super().redirect_request(req, fp, code, msg, headers, resolved_url)


def _build_safe_http_opener() -> urllib.request.OpenerDirector:
    """Build an opener supporting ONLY http/https (no file:// or ftp://)."""
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.HTTPHandler(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
        _SafeRedirectHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener


def _notification_cipher() -> Fernet:
    if _notification_fernet is None:
        raise NotificationConfigError("NOTIFICATION_ENCRYPTION_KEY is not configured")
    return _notification_fernet


def _is_encrypted_value(value: Any) -> bool:
    return (
        isinstance(value, Mapping)
        and set(value) == {_ENCRYPTED_VALUE_KEY}
        and isinstance(value.get(_ENCRYPTED_VALUE_KEY), str)
        and str(value[_ENCRYPTED_VALUE_KEY]).startswith(_ENCRYPTED_VALUE_PREFIX)
    )


def _encrypt_value(value: str) -> dict[str, str]:
    token = _notification_cipher().encrypt(value.encode("utf-8")).decode("ascii")
    return {_ENCRYPTED_VALUE_KEY: _ENCRYPTED_VALUE_PREFIX + token}


def _decrypt_value(value: Mapping[str, Any], path: tuple[str, ...]) -> str:
    raw = str(value.get(_ENCRYPTED_VALUE_KEY) or "")
    if not raw.startswith(_ENCRYPTED_VALUE_PREFIX):
        raise NotificationConfigError(f"{_path_text(path)} has invalid encrypted data")
    try:
        return (
            _notification_cipher()
            .decrypt(raw[len(_ENCRYPTED_VALUE_PREFIX) :].encode("ascii"))
            .decode("utf-8")
        )
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as exc:
        raise NotificationConfigError(
            f"{_path_text(path)} cannot be decrypted"
        ) from exc


def mask_notification_secret(value: str) -> str:
    text = str(value or "")
    if not text:
        return ""
    try:
        parsed = urllib.parse.urlsplit(text)
    except ValueError:
        parsed = None
    if parsed and parsed.scheme and parsed.netloc:
        suffix_source = parsed.path.rstrip("/") or parsed.query
        suffix = suffix_source[-4:] if len(suffix_source) >= 4 else ""
        return f"{parsed.scheme}://{_safe_netloc(parsed)}/****{suffix}"
    if len(text) <= 8:
        return "********"
    return f"{text[:4]}****{text[-4:]}"


def _parse_notification_default(type_: str, field: str, raw: str) -> Any:
    if (type_, field) in _INTEGER_DEFAULT_FIELDS:
        return int(raw)
    if (type_, field) in _BOOLEAN_DEFAULT_FIELDS:
        lowered = raw.strip().lower()
        if lowered not in {"1", "0", "true", "false", "yes", "no", "on", "off"}:
            raise ValueError("invalid boolean")
        return lowered in {"1", "true", "yes", "on"}
    return raw


def notification_default_fields(
    type_: str,
    *,
    environ: Mapping[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    normalized_type = _channel_type(type_)
    environment = _notification_environment if environ is None else environ
    result: dict[str, dict[str, Any]] = {}
    for field, env_name in _CANONICAL_NOTIFICATION_ENV_NAMES.get(
        normalized_type, {}
    ).items():
        raw = environment.get(env_name)
        configured = raw is not None and bool(str(raw).strip())
        item: dict[str, Any] = {
            "env": env_name,
            "configured": configured,
            "sensitive": (
                field == "headers" or _is_sensitive_config_key(normalized_type, field)
            ),
        }
        if configured:
            try:
                value = _parse_notification_default(normalized_type, field, str(raw))
            except (TypeError, ValueError, json.JSONDecodeError):
                item["configured"] = False
                item["invalid"] = True
            else:
                if item["sensitive"]:
                    if isinstance(value, Mapping):
                        item["masked"] = {
                            str(key): mask_notification_secret(str(child))
                            for key, child in value.items()
                        }
                    else:
                        item["masked"] = mask_notification_secret(str(value))
                else:
                    item["value"] = value
        result[field] = item
    return result


def apply_notification_defaults(
    type_: str,
    config: Mapping[str, Any],
    *,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    normalized_type = _channel_type(type_)
    environment = _notification_environment if environ is None else environ
    merged: dict[str, Any] = {}
    for field, env_name in _CANONICAL_NOTIFICATION_ENV_NAMES.get(
        normalized_type, {}
    ).items():
        raw = environment.get(env_name)
        if raw is None or not str(raw).strip():
            continue
        try:
            merged[field] = _parse_notification_default(
                normalized_type, field, str(raw)
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
    for key, value in config.items():
        if value not in ("",):
            merged[str(key)] = value
    return merged


def _channel_type(type_: str) -> str:
    normalized = str(type_ or "").strip().lower()
    if normalized not in SUPPORTED_NOTIFICATION_TYPES:
        raise NotificationConfigError(f"unsupported notification type: {normalized}")
    return normalized


def _path_text(path: tuple[str, ...]) -> str:
    return ".".join(path) or "config"


def _is_env_ref(value: Any) -> bool:
    return isinstance(value, Mapping) and "env" in value


def _normalize_env_ref(value: Any, path: tuple[str, ...]) -> dict[str, str]:
    if not isinstance(value, Mapping) or "env" not in value:
        raise NotificationConfigError(
            f"{_path_text(path)} must be an environment reference"
        )
    unexpected = set(value) - {"env", "configured"}
    if unexpected:
        raise NotificationConfigError(
            f"{_path_text(path)} environment reference has unsupported fields"
        )
    env_name = value.get("env")
    if not isinstance(env_name, str) or not _ENV_NAME_RE.fullmatch(env_name):
        raise NotificationConfigError(
            f"{_path_text(path)} has an invalid environment variable name"
        )
    return {"env": env_name}


def _is_sensitive_config_key(type_: str, key: str) -> bool:
    lowered = key.lower()
    return lowered in _SENSITIVE_CONFIG_KEYS or lowered.endswith(
        ("_token", "_secret", "_password", "_key")
    )


def _url_contains_secret(value: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        return False
    if not parsed.scheme or not parsed.netloc:
        return False
    if parsed.username is not None or parsed.password is not None:
        return True
    return any(
        key.lower() in _SENSITIVE_QUERY_KEYS
        for key, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    )


def _prepare_config_node(
    type_: str,
    value: Any,
    path: tuple[str, ...],
    *,
    header_values: bool = False,
) -> Any:
    if _is_encrypted_value(value):
        return {_ENCRYPTED_VALUE_KEY: str(value[_ENCRYPTED_VALUE_KEY])}
    if _is_env_ref(value):
        return _normalize_env_ref(value, path)
    if isinstance(value, Mapping):
        prepared: dict[str, Any] = {}
        for raw_key, child in value.items():
            if not isinstance(raw_key, str) or not raw_key:
                raise NotificationConfigError(
                    f"{_path_text(path)} keys must be non-empty strings"
                )
            child_path = (*path, raw_key)
            if child in (None, "") and (
                header_values or _is_sensitive_config_key(type_, raw_key)
            ):
                continue
            if header_values or _is_sensitive_config_key(type_, raw_key):
                if _is_encrypted_value(child):
                    prepared[raw_key] = {
                        _ENCRYPTED_VALUE_KEY: str(child[_ENCRYPTED_VALUE_KEY])
                    }
                elif _is_env_ref(child):
                    reference = _normalize_env_ref(child, child_path)
                    resolved = _notification_environment.get(reference["env"])
                    prepared[raw_key] = (
                        _encrypt_value(str(resolved))
                        if _notification_fernet is not None
                        and resolved is not None
                        and str(resolved).strip()
                        else reference
                    )
                elif isinstance(child, str):
                    prepared[raw_key] = _encrypt_value(child)
                else:
                    raise NotificationConfigError(
                        f"{_path_text(child_path)} must be a string"
                    )
                continue
            if raw_key.lower() == "headers":
                if not isinstance(child, Mapping):
                    raise NotificationConfigError(
                        f"{_path_text(child_path)} must be an object"
                    )
                prepared[raw_key] = _prepare_config_node(
                    type_, child, child_path, header_values=True
                )
                continue
            if isinstance(child, str) and _url_contains_secret(child):
                raise NotificationConfigError(
                    f"{_path_text(child_path)} contains credentials and must use an "
                    "environment reference"
                )
            prepared[raw_key] = _prepare_config_node(type_, child, child_path)
        return prepared
    if isinstance(value, list):
        return [
            _prepare_config_node(type_, child, (*path, str(index)))
            for index, child in enumerate(value)
        ]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise NotificationConfigError(
        f"{_path_text(path)} contains a non-JSON configuration value"
    )


def _resolve_config_node(
    value: Any,
    path: tuple[str, ...],
    environ: Mapping[str, str],
) -> Any:
    if _is_encrypted_value(value):
        return _decrypt_value(value, path)
    if _is_env_ref(value):
        ref = _normalize_env_ref(value, path)
        env_name = ref["env"]
        resolved = environ.get(env_name)
        if resolved is None or not str(resolved).strip():
            raise NotificationConfigError(
                f"{_path_text(path)} requires environment variable {env_name}"
            )
        return resolved
    if isinstance(value, Mapping):
        return {
            str(key): _resolve_config_node(child, (*path, str(key)), environ)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [
            _resolve_config_node(child, (*path, str(index)), environ)
            for index, child in enumerate(value)
        ]
    return value


_REQUIRED_CONFIG_FIELDS: dict[str, tuple[tuple[str, ...], ...]] = {
    "feishu": (("url", "webhook"),),
    "dingding": (("url", "webhook"),),
    "wecom": (("url", "webhook"),),
    "gotify": (("url", "webhook"),),
    "telegram": (("bot_token",), ("chat_id",)),
    "bark": (("key",),),
    "smtp": (("host",), ("to", "mail_to"), ("username",), ("password",)),
    "vocechat": (
        ("server_url", "server"),
        ("api_key",),
        ("target_id",),
    ),
}


def _validate_resolved_config(type_: str, config: Mapping[str, Any]) -> None:
    for alternatives in _REQUIRED_CONFIG_FIELDS[type_]:
        if not any(config.get(field) not in (None, "") for field in alternatives):
            joined = " or ".join(alternatives)
            raise NotificationConfigError(
                f"notification type {type_} requires {joined}"
            )
    if type_ in {"feishu", "dingding", "wecom", "gotify"}:
        target = config.get("url") or config.get("webhook")
        if target not in (None, ""):
            validate_outbound_url(str(target), resolve_dns=False)
    elif type_ == "bark":
        endpoint = config.get("endpoint")
        if endpoint not in (None, ""):
            validate_outbound_url(str(endpoint), resolve_dns=False)
    elif type_ == "vocechat":
        server_url = config.get("server_url") or config.get("server")
        if server_url not in (None, ""):
            validate_outbound_url(str(server_url), resolve_dns=False)
        target_id = str(config.get("target_id") or "").strip()
        if any(ch in target_id for ch in ("/", "\\", "?", "#", "\r", "\n")) or ".." in target_id:
            raise NotificationConfigError("vocechat target_id contains illegal characters")
    elif type_ == "smtp":
        host = config.get("host")
        if host not in (None, ""):
            validate_outbound_host(str(host), resolve_dns=False)


def prepare_notification_config(
    type_: str,
    config: Mapping[str, Any],
    *,
    enabled: bool = False,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Validate and normalize a config before it is persisted.

    Literal credentials are encrypted. Existing encrypted values and legacy
    environment references are preserved so older channels keep working.
    """

    normalized_type = _channel_type(type_)
    if not isinstance(config, Mapping):
        raise NotificationConfigError("notification config must be an object")
    prepared = _prepare_config_node(normalized_type, config, ())
    if enabled:
        resolved = _resolve_config_node(
            prepared,
            (),
            _notification_environment if environ is None else environ,
        )
        _validate_resolved_config(normalized_type, resolved)
    return prepared


def resolve_notification_config(
    type_: str,
    config: Mapping[str, Any],
    *,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Resolve environment references immediately before a notification send."""

    normalized_type = _channel_type(type_)
    prepared = prepare_notification_config(normalized_type, config)
    resolved = _resolve_config_node(
        prepared,
        (),
        _notification_environment if environ is None else environ,
    )
    _validate_resolved_config(normalized_type, resolved)
    return resolved


def validate_notification_channel_ready(
    type_: str,
    config: Mapping[str, Any],
    *,
    environ: Mapping[str, str] | None = None,
) -> None:
    """Raise a non-secret-bearing error when a channel cannot be enabled/tested."""

    resolve_notification_config(type_, config, environ=environ)


def _present_config_node(
    value: Any,
    path: tuple[str, ...],
    environ: Mapping[str, str],
) -> Any:
    if _is_encrypted_value(value):
        decrypted = _decrypt_value(value, path)
        return {
            "configured": True,
            "masked": mask_notification_secret(decrypted),
        }
    if _is_env_ref(value):
        ref = _normalize_env_ref(value, path)
        env_name = ref["env"]
        resolved = str(environ.get(env_name, ""))
        configured = bool(resolved.strip())
        return {
            "configured": configured,
            "masked": mask_notification_secret(resolved) if configured else "",
        }
    if isinstance(value, Mapping):
        return {
            str(key): _present_config_node(child, (*path, str(key)), environ)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [
            _present_config_node(child, (*path, str(index)), environ)
            for index, child in enumerate(value)
        ]
    return value


def present_notification_config(
    type_: str,
    config: Mapping[str, Any],
    *,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Return an API/export-safe config without exposing a resolved secret."""

    _channel_type(type_)
    return _present_config_node(
        dict(config) if isinstance(config, Mapping) else {},
        (),
        _notification_environment if environ is None else environ,
    )


def present_notification_channel(
    channel: Mapping[str, Any], *, environ: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """Return a channel row with both object and legacy JSON safe config forms."""

    presented = dict(channel)
    raw_config = channel.get("config", channel.get("config_json", {}))
    if isinstance(raw_config, str):
        try:
            raw_config = json.loads(raw_config or "{}")
        except (TypeError, json.JSONDecodeError):
            raw_config = {}
    if not isinstance(raw_config, Mapping):
        raw_config = {}
    try:
        config = present_notification_config(
            str(channel.get("type") or ""), raw_config, environ=environ
        )
    except NotificationConfigError:
        config = {}
    presented["config"] = config
    presented["config_json"] = json.dumps(config, ensure_ascii=False)
    raw_events = channel.get("events", channel.get("events_json"))
    if isinstance(raw_events, str):
        try:
            raw_events = json.loads(raw_events)
        except json.JSONDecodeError:
            raw_events = []
    presented["events"] = (
        [str(event) for event in raw_events] if isinstance(raw_events, list) else []
    )
    return presented


def notification_channel_accepts_event(
    channel: Mapping[str, Any], event_type: str
) -> bool:
    """Apply ``events_json`` subscriptions; empty/missing means legacy all-events."""

    raw_events = channel.get("events_json")
    if raw_events in (None, "", []):
        return True
    if isinstance(raw_events, str):
        try:
            raw_events = json.loads(raw_events)
        except json.JSONDecodeError:
            return False
    if not isinstance(raw_events, list):
        return False
    if not raw_events:
        return True
    events = {str(item).strip() for item in raw_events if str(item).strip()}
    return "*" in events or event_type in events


def _allow_sensitive_logs() -> bool:
    env_val = os.getenv("LOG_SENSITIVE_VALUES")
    if env_val is not None:
        return env_val.strip().lower() in {"1", "true", "yes", "on"}
    if _configured_log_sensitive_values is not None:
        return bool(_configured_log_sensitive_values)
    return False


def _body_log_preview(value: str) -> str:
    if _allow_sensitive_logs():
        return value
    return f"<redacted len={len(value)}>"


def _response_log_preview(value: str, limit: int = 300) -> str:
    if _allow_sensitive_logs():
        return value[:limit]
    return "***"


def _http_detail_for_log(detail: str) -> str:
    if not detail:
        return ""
    if _allow_sensitive_logs():
        return detail
    return " | response: ***"


def _redact_log_text(text: str, *, force: bool = False) -> str:
    if not force and _allow_sensitive_logs():
        return text
    redacted = text
    redacted = re.sub(r"(/bot)[^/\s]+", r"\1***", redacted)
    redacted = re.sub(
        r"(?i)(access_token|api_key|bot_token|push_key|pushkey|token|password|key)=([^&\s]+)",
        r"\1=***",
        redacted,
    )
    redacted = re.sub(
        r"(?i)(Authorization|X-API-Key)(['\"]?\s*[:=]\s*['\"]?)[^,'\"\s}]+",
        r"\1\2***",
        redacted,
    )
    # Dict/JSON representations use a colon rather than a query-string equals
    # sign. Handle both quote styles without relying on the input being valid
    # JSON (Python dict reprs are common in diagnostic messages).
    sensitive_names = (
        r"access_token|api|api_key|authorization|auth|bot_token|client_secret|"
        r"credential|credentials|key|pass|passwd|password|private_key|pwd|"
        r"push_key|pushkey|secret|token|url|user|webhook|webhook_url|x-api-key"
    )
    redacted = re.sub(
        rf"(?i)(['\"]?(?:{sensitive_names})['\"]?\s*[:=]\s*)(['\"])[^'\"]*\2",
        r"\1'***'",
        redacted,
    )
    redacted = re.sub(
        rf"(?i)(['\"]?(?:{sensitive_names})['\"]?\s*[:=]\s*)([^,\s}}\]]+)",
        r"\1***",
        redacted,
    )

    def redact_url(match: re.Match[str]) -> str:
        raw = match.group(0)
        try:
            parsed = urllib.parse.urlsplit(raw)
        except ValueError:
            return "***"
        return urllib.parse.urlunsplit(
            (parsed.scheme, _safe_netloc(parsed), "/***", "", "")
        )

    # Capability URLs can carry the credential in an opaque path segment, so
    # query-only redaction is insufficient (Feishu and generic webhooks are
    # common examples).
    redacted = re.sub(r"https?://[^\s'\"<>]+", redact_url, redacted)
    return redacted


def notification_error_message(exc: BaseException) -> str:
    """Build a bounded, unconditionally redacted error suitable for an API."""

    if isinstance(exc, HttpRequestError):
        reason = _redact_log_text(str(exc.reason), force=True).strip()
        return f"HTTP {exc.code} {reason or 'request failed'}"[:200]
    return f"notification delivery failed ({exc.__class__.__name__})"


def redact_notification_log_value(value: Any) -> Any:
    """Recursively redact resolved notification configuration for logging."""

    if _allow_sensitive_logs():
        return value
    if isinstance(value, Mapping):
        redacted: dict[str, Any] = {}
        for key, child in value.items():
            key_text = str(key)
            if key_text.lower() == "headers":
                redacted[key_text] = (
                    {str(header): "***" for header in child}
                    if isinstance(child, Mapping)
                    else "***"
                )
            elif (
                key_text.lower() in _LOG_SENSITIVE_CONFIG_KEYS
                or key_text.lower().endswith(("_token", "_secret", "_password", "_key"))
            ):
                redacted[key_text] = "***"
            else:
                redacted[key_text] = redact_notification_log_value(child)
        return redacted
    if isinstance(value, list):
        return [redact_notification_log_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_notification_log_value(item) for item in value)
    if isinstance(value, str):
        return _redact_log_text(value)
    return value


def print(*args: Any, **kwargs: Any) -> None:  # noqa: A001 - module-local log bridge
    sep = str(kwargs.get("sep", " "))
    logger.info(
        _redact_log_text(
            sep.join(str(redact_notification_log_value(arg)) for arg in args)
        )
    )


DEFAULT_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Connection": "keep-alive",
}


class HttpRequestError(Exception):
    def __init__(self, code: int, reason: str, detail: str = "") -> None:
        self.code = code
        self.reason = reason
        self.detail = detail
        super().__init__(f"HTTP {code} {reason}")

    def __str__(self) -> str:
        suffix = (
            f" | response: {self.detail}"
            if self.detail and _allow_sensitive_logs()
            else ""
        )
        return f"HTTP {self.code} {self.reason}{suffix}"


class NotificationManager:
    def __init__(self, db: Database) -> None:
        self.db = db

    def selected_channels(
        self, event_type: str, payload: dict[str, Any]
    ) -> list[dict[str, Any]]:
        device_id = payload.get("device_id") or ""
        channels = (
            self.db.list_notification_channels_for_device(device_id)
            if device_id
            else self.db.list_notification_channels()
        )
        result, seen = [], set()
        for channel in channels:
            fingerprint = (channel["type"], channel.get("config_json") or "{}")
            if (
                channel.get("enabled")
                and notification_channel_accepts_event(channel, event_type)
                and fingerprint not in seen
            ):
                seen.add(fingerprint)
                result.append(channel)
        return result

    def send(self, event_type: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        results = []
        for channel in self.selected_channels(event_type, payload):
            try:
                self.send_to_channel(channel, event_type, payload)
                results.append({"channel_id": channel["id"], "success": True})
            except Exception as exc:
                error = notification_error_message(exc)
                print(f"notification channel {channel['id']} failed: {error}")
                results.append(
                    {"channel_id": channel["id"], "success": False, "error": error}
                )
        return results

    def send_to_channel(
        self, channel: dict[str, Any], event_type: str, payload: dict[str, Any]
    ) -> None:
        """向指定渠道发送通知（用于测试），即使渠道未启用也会发送"""
        raw_config = json.loads(channel.get("config_json") or "{}")
        config = resolve_notification_config(channel["type"], raw_config)
        safe_config = redact_notification_log_value(config)
        print(
            f"[send_to_channel] type={channel['type']} event={event_type} "
            f"config={safe_config}"
        )
        try:
            self._send_one(channel["type"], config, event_type, payload)
        except NotificationConfigError:
            raise
        except Exception as exc:
            raise NotificationDeliveryError(notification_error_message(exc)) from None

    def _send_one(
        self,
        type_: str,
        config: dict[str, Any],
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        # 渠道分发通过注册表完成：新增渠道在 notify_channels 包内注册即可，
        # 本方法无需修改。渠道发送函数统一签名
        # send(manager, config, event_type, payload) -> None。
        sender = get_sender(type_)
        if sender is None:
            raise NotificationConfigError(
                f"notification channel type not registered: {type_}"
            )
        _validate_resolved_config(type_, config)
        sender(self, config, event_type, payload)

    def _open_url(self, req: urllib.request.Request, *, timeout: float = 10):
        validate_outbound_url(req.full_url, resolve_dns=True)
        return _build_safe_http_opener().open(req, timeout=timeout)

    def _post_json(
        self, url: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> bytes:
        safe_url = validate_outbound_url(url, resolve_dns=False)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(safe_url, data=data, method="POST")
        self._add_http_headers(req, headers, content_type="application/json")
        try:
            with self._open_url(req, timeout=10) as resp:
                resp_body = resp.read()
                if resp_body:
                    print(
                        f"[_post_json] status={resp.status} "
                        f"body={_response_log_preview(resp_body.decode('utf-8', errors='replace'))}"
                    )
                return resp_body
        except urllib.error.HTTPError as exc:
            detail = self._read_http_error(exc)
            print(
                f"[_post_json] HTTPError code={exc.code} reason={exc.reason}"
                f"{_http_detail_for_log(detail)}"
            )
            raise HttpRequestError(
                exc.code, str(exc.reason), detail.removeprefix(" | response: ")
            ) from exc

    def _post_form(
        self,
        url: str,
        body: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> bytes:
        safe_url = validate_outbound_url(url, resolve_dns=False)
        data = urllib.parse.urlencode(body).encode("utf-8")
        req = urllib.request.Request(safe_url, data=data, method="POST")
        self._add_http_headers(
            req, headers, content_type="application/x-www-form-urlencoded"
        )
        try:
            with self._open_url(req, timeout=10) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            detail = self._read_http_error(exc)
            print(
                f"[_post_form] HTTPError code={exc.code} reason={exc.reason}"
                f"{_http_detail_for_log(detail)}"
            )
            raise HttpRequestError(
                exc.code, str(exc.reason), detail.removeprefix(" | response: ")
            ) from exc

    def _get(self, url: str) -> bytes:
        safe_url = validate_outbound_url(url, resolve_dns=False)
        req = urllib.request.Request(safe_url, method="GET")
        self._add_http_headers(req)
        try:
            with self._open_url(req, timeout=10) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            detail = self._read_http_error(exc)
            print(
                f"[_get] HTTPError code={exc.code} reason={exc.reason}"
                f"{_http_detail_for_log(detail)}"
            )
            raise HttpRequestError(
                exc.code, str(exc.reason), detail.removeprefix(" | response: ")
            ) from exc

    def _add_http_headers(
        self,
        req: urllib.request.Request,
        headers: dict[str, str] | None = None,
        content_type: str | None = None,
    ) -> None:
        custom = headers or {}
        custom_keys = {key.lower() for key in custom}
        if content_type and "content-type" not in custom_keys:
            req.add_header("Content-Type", content_type)
        for key, value in DEFAULT_BROWSER_HEADERS.items():
            if key.lower() not in custom_keys:
                req.add_header(key, value)
        if "referer" not in custom_keys:
            req.add_header("Referer", self._referer_for(req.full_url))
        for key, value in custom.items():
            req.add_header(key, str(value))

    def _referer_for(self, url: str) -> str:
        parsed = urllib.parse.urlsplit(url)
        if not parsed.scheme or not parsed.netloc:
            return ""
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "/", "", ""))

    def _read_http_error(self, exc: urllib.error.HTTPError) -> str:
        try:
            err_body = exc.read()
            if err_body:
                return (
                    f" | response: {err_body.decode('utf-8', errors='replace')[:500]}"
                )
        except Exception:
            pass
        return ""

    def _device_label(self, payload: dict[str, Any]) -> str:
        """从 payload 提取设备型号作为通知前缀，兜底 'air8000'。
        与设备端 fmt_text 第一行 `{DEVICE_MODEL} {event_type}` 对齐。
        """
        return str(payload.get("device_model") or "air8000")

    def _text(self, event_type: str, payload: dict[str, Any]) -> str:
        """生成纯文本通知消息，与设备端 util_notify.lua fmt_text 格式一致"""
        device_label = self._device_label(payload)

        # 设备错误事件：专用格式化（设备即将重启时上报）
        if event_type == "device_error":
            lines = [f"{device_label} 设备错误通知"]
            if payload.get("device_id"):
                lines.append(f"设备: {payload['device_id']}")
            if payload.get("error_type"):
                lines.append(f"错误类型: {payload['error_type']}")
            if payload.get("boot_reason"):
                lines.append(f"重启原因: {payload['boot_reason']}")
            if payload.get("ts"):
                ts = (
                    int(payload["ts"]) if isinstance(payload["ts"], (int, float)) else 0
                )
                if ts > 0:
                    from datetime import datetime, timedelta, timezone

                    dt = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8)))
                    lines.append(f"时间: {dt.strftime('%Y-%m-%d %H:%M:%S')}")
            if payload.get("uptime") is not None:
                uptime_s = (
                    int(payload["uptime"]) // 1000
                    if isinstance(payload["uptime"], (int, float))
                    else 0
                )
                h, m, s = uptime_s // 3600, (uptime_s % 3600) // 60, uptime_s % 60
                lines.append(f"运行时长: {h:02d}:{m:02d}:{s:02d}")
            if payload.get("log_content"):
                content = str(payload["log_content"])
                # VoceChat markdown 单条消息限制约 4096 字符，保留足够空间给日志正文
                if len(content) > 3000:
                    content = content[:3000] + "\n... [truncated]"
                lines.append(f"日志内容:\n{content}")
            return "\n".join(lines)

        # 设备上下线事件：由管理端在 status/boot 状态翻转时生成
        if event_type in ("device_offline", "device_online"):
            import datetime

            title = "设备离线通知" if event_type == "device_offline" else "设备上线通知"
            lines = [f"{device_label} {title}"]
            if payload.get("device_id"):
                lines.append(f"设备: {payload['device_id']}")
            if payload.get("alias"):
                lines.append(f"别名: {payload['alias']}")
            lines.append(
                f"时间: {datetime.datetime.now(ASIA_SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')}"
            )
            return "\n".join(lines)

        lines = [f"{device_label} {event_type}"]

        # 短信事件：payload 含 direction 和 sender
        if payload.get("direction") and payload.get("sender"):
            sim_slot = payload.get("sim_id")
            if isinstance(sim_slot, (int, float)) and sim_slot >= 0:
                sim_label = f"SIM {int(sim_slot)}"
            else:
                sim_label = "SIM ?"
            if payload.get("carrier_name"):
                sim_label += f" | {payload['carrier_name']}"
            direction = "[收信]" if payload.get("direction") == "inbound" else "[发信]"
            lines.append(f"{direction} | {sim_label} | {payload.get('receiver', '?')}")
            lines.append(f"[发送方] | {payload.get('sender', '?')}")
            content = payload.get("content")
            lines.append(str(content) if content else "(无内容)")
            return "\n".join(lines)

        # 设备状态事件：payload 含 device_id
        if payload.get("device_id"):
            lines.append(f"设备: {payload['device_id']}")
            if payload.get("sim_id") is not None:
                lines.append(f"SIM: {payload['sim_id']}")
            if payload.get("msisdn"):
                lines.append(f"手机号码: {payload['msisdn']}")
            if payload.get("iccid"):
                lines.append(f"ICCID: {payload['iccid']}")
            if payload.get("imsi"):
                lines.append(f"IMSI: {payload['imsi']}")
            lines.append(f"网络: {payload.get('network', '?')}")
            if payload.get("ip"):
                lines.append(f"IP: {payload['ip']}")
            if payload.get("csq") is not None:
                lines.append(f"信号: {payload['csq']}")
            if payload.get("mobile_status") is not None:
                lines.append(f"注册状态: {payload['mobile_status']}")
            if payload.get("message"):
                lines.append(str(payload["message"]))
            return "\n".join(lines)

        # 通用事件：遍历 payload 键值（与设备端 fmt_text else 分支对齐）
        for k, v in payload.items():
            if isinstance(k, str) and k not in ("ts", "event", "device_model"):
                val = (
                    json.dumps(v, ensure_ascii=False)
                    if isinstance(v, (dict, list))
                    else str(v)
                )
                lines.append(f"{k}: {val}")
        return "\n".join(lines)

    def _text_markdown(self, event_type: str, payload: dict[str, Any]) -> str:
        """生成 Markdown 格式通知文本，与设备端 util_notify.lua fmt_event_markdown 格式一致"""
        device_label = self._device_label(payload)

        # 设备错误事件：完整错误日志（与 _text() 格式对齐，不使用代码块确保兼容性）
        if event_type == "device_error":
            lines = [f"**{device_label} — 设备错误通知**", ""]
            if payload.get("device_id"):
                lines.append(f"> 设备: `{payload['device_id']}`")
            if payload.get("error_type"):
                lines.append(f"> 错误类型: `{payload['error_type']}`")
            if payload.get("boot_reason"):
                lines.append(f"> 重启原因: `{payload['boot_reason']}`")
            if payload.get("ts"):
                ts = (
                    int(payload["ts"]) if isinstance(payload["ts"], (int, float)) else 0
                )
                if ts > 0:
                    from datetime import datetime, timedelta, timezone

                    dt = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8)))
                    lines.append(f"> 时间: `{dt.strftime('%Y-%m-%d %H:%M:%S')}`")
            if payload.get("log_content"):
                lines.append("")
                lines.append("**日志内容:**")
                lines.append("")
                content = str(payload["log_content"])
                # 与 _text() 纯文本格式保持一致的结构，逐行展示日志
                for line in content.splitlines():
                    lines.append(f"> {line}")
            return "\n".join(lines)

        # 设备上下线事件：由管理端在 status/boot 状态翻转时生成
        if event_type in ("device_offline", "device_online"):
            import datetime

            title = "设备离线通知" if event_type == "device_offline" else "设备上线通知"
            lines = [f"**{device_label} — {title}**", ""]
            if payload.get("device_id"):
                lines.append(f"> 设备: `{payload['device_id']}`")
            if payload.get("alias"):
                lines.append(f"> 别名: `{payload['alias']}`")
            lines.append(
                f"> 时间: `{datetime.datetime.now(ASIA_SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')}`"
            )
            return "\n".join(lines)

        lines = [f"**{device_label} · {event_type}**"]

        # 短信事件：payload 含 direction 和 sender
        if payload.get("direction") and payload.get("sender"):
            sim_slot = payload.get("sim_id")
            if isinstance(sim_slot, (int, float)) and sim_slot >= 0:
                sim_label = f"SIM `{int(sim_slot)}`"
            else:
                sim_label = "SIM `?`"
            if payload.get("carrier_name"):
                sim_label += f" | `{payload['carrier_name']}`"
            direction = "[收信]" if payload.get("direction") == "inbound" else "[发信]"
            lines.append("")
            lines.append(
                f"> {direction} | {sim_label} | `{payload.get('receiver', '?')}`"
            )
            lines.append(f"> [发送方] | `{payload.get('sender', '?')}`")
            lines.append("")
            sms_content = payload.get("content")
            if not sms_content:
                lines.append("> *(无内容)*")
            else:
                for line in str(sms_content).splitlines():
                    lines.append(f"> {line}")
        # 设备状态事件：payload 含 device_id — Markdown 表格格式
        elif payload.get("device_id"):
            t = payload
            lines.append("")
            lines.append("| 项目 | 值 |")
            lines.append("|------|-----|")
            lines.append(f"| 设备 | `{t.get('device_id', '?')}` |")
            if t.get("sim_id") is not None:
                lines.append(f"| SIM | `{t['sim_id']}` |")
            if t.get("msisdn"):
                lines.append(f"| 手机号码 | `{t['msisdn']}` |")
            if t.get("iccid"):
                lines.append(f"| ICCID | `{t['iccid']}` |")
            if t.get("imsi"):
                lines.append(f"| IMSI | `{t['imsi']}` |")
            if t.get("network"):
                lines.append(f"| 网络 | `{t['network']}` |")
            if t.get("ip"):
                lines.append(f"| IP | `{t['ip']}` |")
            if t.get("csq") is not None:
                lines.append(f"| 信号 CSQ | `{t['csq']}` |")
            if t.get("mobile_status") is not None:
                lines.append(f"| 注册状态 | `{t['mobile_status']}` |")
        # 通用事件：遍历 payload 键值（与设备端 fmt_event_markdown else 分支对齐）
        else:
            for k, v in payload.items():
                if isinstance(k, str) and k not in ("ts", "event", "device_model"):
                    val = (
                        json.dumps(v, ensure_ascii=False)
                        if isinstance(v, (dict, list))
                        else str(v)
                    )
                    lines.append(f"> **{k}**: `{val}`")

        return "\n".join(lines)


class NotificationDispatcher:
    """SQLite 投递记录是唯一队列；停机与重启保留未完成的通知。"""

    def __init__(self, manager: NotificationManager, maxsize: int = 512) -> None:
        self.manager = manager
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self.after_delivery = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="notification-dispatcher", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=12)

    def enqueue(self, event_type: str, payload: dict[str, Any]) -> None:
        stable_id = (
            payload.get("_sms_row_id")
            or payload.get("execution_id")
            or payload.get("command_id")
            or payload.get("message_id")
        )
        if event_type == "scheduled_sms_failed":
            stable_id = payload.get("execution_id") or payload.get("command_id") or stable_id
        event_key = (
            f"{event_type}:{payload.get('device_id', '')}:{stable_id or uuid.uuid4()}"
        )
        self.manager.db.enqueue_notification_deliveries(
            event_key,
            event_type,
            payload,
            self.manager.selected_channels(event_type, payload),
        )
        self._wake.set()

    def run_once(self) -> bool:
        item = self.manager.db.claim_notification_delivery()
        if not item:
            return False
        error = None
        try:
            channel = self.manager.db._query_one(
                "SELECT * FROM notification_channels WHERE uuid=?",
                (item["channel_uuid"],),
            )
            if not channel or not channel["enabled"]:
                raise NotificationConfigError(
                    "notification channel removed or disabled"
                )
            self.manager.send_to_channel(
                channel, item["event_type"], json.loads(item["payload_json"])
            )
        except Exception as exc:
            error = notification_error_message(exc)
            print(f"notification delivery {item['id']} failed: {error}")
        self.manager.db.finish_notification_delivery(item, error)
        if self.after_delivery:
            try:
                self.after_delivery(item["event_type"], json.loads(item["payload_json"]))
            except Exception:
                logger.exception("notification receipt deferred; device replay will recover it")
        return True

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                if self.run_once():
                    continue
            except Exception as exc:
                print(f"notification worker failed; durable record retained: {exc}")
            self._wake.wait(1)
            self._wake.clear()


# 渠道注册：必须在模块其余部分定义完成后再导入渠道包，
# 各渠道模块会反向访问本模块的模板与日志辅助，避免循环导入。
register_all()
