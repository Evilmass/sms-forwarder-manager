from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from typing import Any, Callable

from .config import Settings

try:  # pragma: no cover - only exercised when paho-mqtt is installed
    import paho.mqtt.client as mqtt
except Exception:  # pragma: no cover
    mqtt = None


MessageHandler = Callable[[str, dict[str, Any]], None]
DeadLetterHandler = Callable[[str, dict[str, Any], str], None]
logger = logging.getLogger(__name__)

_ERROR_MESSAGES: dict[str, dict[int, str]] = {
    "connect": {
        4: "bad username or password",
        5: "not authorized, check MQTT username and password",
        134: "bad username or password",
        135: "not authorized",
    },
    "disconnect": {
        5: "connection refused, check MQTT username and password",
        11: "authentication failed",
        12: "ACL denied",
    },
}


def format_rc_error(kind: str, rc: Any) -> str:
    try:
        code: int | None = int(getattr(rc, "value", rc))
    except (TypeError, ValueError):
        code = None
    detail = _ERROR_MESSAGES[kind].get(code) if code is not None else None
    return f"{kind} rc={rc}: {detail}" if detail else f"{kind} rc={rc}"


class MqttService:
    _NON_RETRYABLE_ERRORS = (
        ValueError,
        TypeError,
        KeyError,
        sqlite3.ProgrammingError,
        sqlite3.IntegrityError,
        sqlite3.InterfaceError,
    )

    def __init__(
        self,
        settings: Settings,
        on_message: MessageHandler,
        on_dead_letter: DeadLetterHandler | None = None,
        *,
        max_ingest_retries: int = 5,
    ) -> None:
        self.settings = settings
        self.on_message = on_message
        self.on_dead_letter = on_dead_letter
        self.max_ingest_retries = max(1, int(max_ingest_retries))
        self.client: Any = None
        self.connected = False
        self.last_error: str | None = None
        self._disconnected_at: float | None = None
        self._last_connected_at: float | None = None
        self._force_offline = False
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._subscriptions: set[int] = set()
        self.subscribed = False
        self.ingest_failures = 0
        self.invalid_messages = 0
        self.dead_letters = 0

    def start(self) -> None:
        if not self.settings.mqtt_enabled:
            self.last_error = "disabled"
            self.connected = False
            self._force_offline = True
            return
        if mqtt is None:
            self.last_error = "paho-mqtt is not installed"
            self.connected = False
            self._force_offline = True
            return
        with self._lock:
            if self.client is not None:
                return
            self._stop.clear()
            self.client = self._build_client()
            self.connected = False
            self.last_error = None
            self._force_offline = False
            try:
                self.client.connect_async(
                    self.settings.mqtt_host,
                    self.settings.mqtt_port,
                    keepalive=60,
                )
                self.client.loop_start()
            except Exception as exc:
                self.last_error = str(exc)
                self.connected = False
                self._force_offline = True
                self.client = None

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            if self.client is None:
                return
            try:
                self.client.loop_stop()
                self.client.disconnect()
            finally:
                self.client = None
                self.connected = False

    def publish_command(
        self,
        device_id: str,
        payload: dict[str, Any],
        device_model: str | None = None,
    ) -> tuple[bool, str | None]:
        if self.client is None:
            return False, self.last_error or "mqtt client is not running"
        prefix = (
            device_model or self.settings.default_device_model or "air8000"
        ).strip()
        if prefix == "Air8000":
            prefix = "air8000"
        topic = f"{prefix}/{device_id}/down/command"
        try:
            info = self.client.publish(
                topic,
                json.dumps(payload, ensure_ascii=False),
                qos=self.settings.mqtt_qos,
            )
            if getattr(info, "rc", 0) != 0:
                return False, f"publish rc={info.rc}"
            return True, None
        except Exception as exc:
            return False, str(exc)

    def status(self) -> dict[str, Any]:
        effective_connected = self.connected
        can_debounce = (
            self.settings.mqtt_enabled
            and self._last_connected_at is not None
            and not self._force_offline
            and not self._last_error_requires_offline()
        )
        if (
            not self.connected
            and self._disconnected_at is not None
            and can_debounce
            and time.time() - self._disconnected_at < 15
        ):
            effective_connected = True
        if not self.settings.mqtt_enabled:
            effective_connected = False
        return {
            "enabled": self.settings.mqtt_enabled,
            "connected": effective_connected,
            "last_error": self.last_error,
            "subscribed": self.subscribed,
            "ingest_failures": self.ingest_failures,
            "invalid_messages": self.invalid_messages,
            "dead_letters": self.dead_letters,
        }

    def _build_client(self) -> Any:
        if not self.settings.mqtt_client_id.strip():
            raise ValueError("MQTT_CLIENT_ID must be stable and nonempty")
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=self.settings.mqtt_client_id,
            clean_session=False,
            manual_ack=True,
        )
        if self.settings.mqtt_username:
            client.username_pw_set(
                self.settings.mqtt_username,
                self.settings.mqtt_password,
            )
        if self.settings.mqtt_tls:
            client.tls_set()
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.on_subscribe = self._on_subscribe
        return client

    def _on_connect(
        self,
        client: Any,
        _userdata: Any,
        _flags: Any,
        rc: Any,
        _properties: Any = None,
    ) -> None:
        code = self._reason_code(rc)
        self.connected = code == 0
        if self.connected:
            self._last_connected_at = time.time()
            self._disconnected_at = None
            self._force_offline = False
            self.last_error = None
            self.subscribed = False
            self._subscriptions.clear()
            for topic in ("+/+/up/+", "+/+/status"):
                rc, mid = client.subscribe(topic, qos=max(1, self.settings.mqtt_qos))
                if rc != 0:
                    self.last_error = f"subscribe failed: {topic}, rc={rc}"
                    self._force_offline, self.connected = True, False
                    return
                self._subscriptions.add(mid)
            return
        self._disconnected_at = time.time()
        self._force_offline = True
        self.last_error = self._format_connect_error(rc)

    def _on_disconnect(
        self,
        _client: Any,
        _userdata: Any,
        _flags: Any,
        rc: Any = None,
        _properties: Any = None,
    ) -> None:
        if rc is None:
            rc = _flags  # 兼容直接调用旧回调签名的本地检查。
        self.connected = False
        self.subscribed = False
        self._disconnected_at = time.time()
        code = self._reason_code(rc)
        if code:
            self._force_offline = self._is_immediate_disconnect_error(code)
            self.last_error = self._format_disconnect_error(rc)
        else:
            self._force_offline = False

    def _on_subscribe(
        self,
        _client: Any,
        _userdata: Any,
        mid: int,
        granted_qos: Any,
        _properties: Any = None,
    ) -> None:
        if mid not in self._subscriptions:
            return
        if not granted_qos or any(
            self._reason_code(code) not in {0, 1, 2} for code in granted_qos
        ):
            self.subscribed = False
            self._force_offline, self.connected = True, False
            self.last_error = f"subscription rejected: mid={mid}"
            logger.error(self.last_error)
            return
        self._subscriptions.discard(mid)
        self.subscribed = not self._subscriptions

    def _record_dead_letter(
        self, topic: str, payload: dict[str, Any], error: str
    ) -> bool:
        if self.on_dead_letter is None:
            return False
        try:
            self.on_dead_letter(topic, payload, error)
            self.dead_letters += 1
            return True
        except Exception:
            logger.exception("failed to persist MQTT dead letter for topic=%s", topic)
            return False

    def _on_message(self, client: Any, _userdata: Any, msg: Any) -> None:
        try:
            parts = msg.topic.split("/")
            if not (
                (len(parts) == 4 and parts[2] == "up")
                or (len(parts) == 3 and parts[2] == "status")
            ):
                raise ValueError("invalid topic")
            text = msg.payload.decode("utf-8")
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                state = text.strip().lower()
                if len(parts) != 3 or state not in {"online", "offline"}:
                    raise ValueError("invalid JSON payload") from None
                payload = {
                    "event": msg.topic.rsplit("/", 1)[-1],
                    "status": state,
                    "online": state == "online",
                    "raw": text,
                }
            if not isinstance(payload, dict):
                raise ValueError("payload must be an object")
            for field in (
                "message_id",
                "command_id",
                "content",
                "sender",
                "receiver",
                "iccid",
                "imsi",
                "imei",
                "sim_id",
                "ts",
                "event",
                "direction",
                "status",
                "error",
                "device_model",
                "fallback_state",
                "schedule_task_id",
                "schedule_task_uuid",
                "execution_id",
            ):
                if payload.get(field) is not None and not isinstance(
                    payload[field], (str, int, float)
                ):
                    raise ValueError(f"invalid scalar field: {field}")
        except (UnicodeError, ValueError) as exc:
            self.invalid_messages += 1
            logger.warning("discard invalid MQTT message: %s", exc)
            if msg.qos:
                client.ack(msg.mid, msg.qos)
            return

        # 仅在业务事务落盘后 PUBACK。非重试型毒丸消息立即落入死信表并确认放行；
        # 临时存储故障保留原消息并有限重试，停机不确认以待持久会话重投。
        attempts = 0
        while not self._stop.is_set():
            try:
                self.on_message(msg.topic, payload)
            except self._NON_RETRYABLE_ERRORS as exc:
                self.invalid_messages += 1
                logger.warning("discard invalid MQTT business payload: %s", exc)
                self._record_dead_letter(
                    msg.topic, payload, f"{exc.__class__.__name__}: {exc}"
                )
                break
            except Exception as exc:
                attempts += 1
                self.ingest_failures += 1
                self.last_error = f"message persistence error: {exc}"
                logger.exception("MQTT ingestion failed; acknowledgement deferred")
                if (
                    self.on_dead_letter is not None
                    and attempts >= self.max_ingest_retries
                    and self._record_dead_letter(
                        msg.topic, payload, f"{exc.__class__.__name__}: {exc}"
                    )
                ):
                    break
                if self._stop.wait(1):
                    return
            else:
                break
        else:
            return
        if msg.qos:
            rc = client.ack(msg.mid, msg.qos)
            if rc != 0:
                self.last_error = f"message acknowledgement failed: rc={rc}"

    @staticmethod
    def _reason_code(rc: Any) -> int | None:
        try:
            return int(getattr(rc, "value", rc))
        except (TypeError, ValueError):
            return None

    def _format_connect_error(self, rc: Any) -> str:
        return format_rc_error("connect", rc)

    def _format_disconnect_error(self, rc: Any) -> str:
        return format_rc_error("disconnect", rc)

    def _is_immediate_disconnect_error(self, rc: Any) -> bool:
        return self._reason_code(rc) in {5, 11, 12, 134, 135}

    def _last_error_requires_offline(self) -> bool:
        if not self.last_error:
            return False
        return self.last_error.startswith("connect rc=") or self.last_error.startswith(
            ("disconnect rc=5", "disconnect rc=11", "disconnect rc=12")
        )
