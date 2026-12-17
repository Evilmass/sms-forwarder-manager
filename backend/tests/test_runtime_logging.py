from __future__ import annotations

import logging
import tempfile
from datetime import datetime
from pathlib import Path

from backend.db import ASIA_SHANGHAI
from backend.runtime_logging import CalendarPathFileHandler


def _record(message: str, recorded_at: datetime) -> logging.LogRecord:
    record = logging.LogRecord(
        name="backend.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )
    record.created = recorded_at.timestamp()
    return record


def test_runtime_logs_use_year_and_month_day_paths() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "logs"
        handler = CalendarPathFileHandler(root)
        try:
            handler.emit(
                _record(
                    "first day",
                    datetime(2025, 12, 31, 23, 59, tzinfo=ASIA_SHANGHAI),
                )
            )
            handler.emit(
                _record(
                    "next year",
                    datetime(2026, 1, 1, 0, 0, tzinfo=ASIA_SHANGHAI),
                )
            )
        finally:
            handler.close()

        first = root / "2025" / "12-31.log"
        second = root / "2026" / "01-01.log"
        assert "first day" in first.read_text(encoding="utf-8")
        assert "next year" in second.read_text(encoding="utf-8")


def test_runtime_log_handler_appends_utf8() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "logs"
        when = datetime(2026, 7, 22, 10, 30, tzinfo=ASIA_SHANGHAI)
        for message in ("启动完成", "来电事件已接收"):
            handler = CalendarPathFileHandler(root)
            try:
                handler.emit(_record(message, when))
            finally:
                handler.close()

        content = (root / "2026" / "07-22.log").read_text(encoding="utf-8")
        assert "启动完成" in content
        assert "来电事件已接收" in content
