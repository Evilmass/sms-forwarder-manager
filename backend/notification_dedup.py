"""TTL based de-duplication for MQTT triggered notifications."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from typing import Any

DEFAULT_TTL_SECONDS = 120.0


class NotificationDedup:
    def __init__(self, ttl_seconds: float = DEFAULT_TTL_SECONDS) -> None:
        self.ttl_seconds = ttl_seconds
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def key_for(event: str, payload: dict[str, Any]) -> str:
        stable = payload.get("message_id") or payload.get("command_id")
        if stable:
            return f"{event}:{payload.get('device_id', '')}:{stable}"
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return f"{event}:{digest}"

    def accept(
        self, event: str, payload: dict[str, Any], *, remember: bool = True
    ) -> bool:
        """Return True the first time an event payload is seen within the TTL."""

        key = self.key_for(event, payload)
        now = time.monotonic()
        with self._lock:
            expired = [
                item
                for item, seen in self._seen.items()
                if now - seen > self.ttl_seconds
            ]
            for item in expired:
                self._seen.pop(item, None)
            if key in self._seen:
                return False
            if remember:
                self._seen[key] = now
        return True
