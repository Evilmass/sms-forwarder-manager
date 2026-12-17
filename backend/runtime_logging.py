from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import TextIO

from .db import ASIA_SHANGHAI


class ShanghaiFormatter(logging.Formatter):
    """Format record timestamps in the application's canonical timezone."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        value = datetime.fromtimestamp(record.created, ASIA_SHANGHAI)
        if datefmt:
            return value.strftime(datefmt)
        return value.isoformat(timespec="milliseconds")


class CalendarPathFileHandler(logging.Handler):
    """Write records to ``<root>/<year>/<month>-<day>.log``."""

    def __init__(self, root_dir: Path | str) -> None:
        super().__init__(level=logging.INFO)
        self.root_dir = Path(root_dir)
        self._date_key: tuple[int, int, int] | None = None
        self._stream: TextIO | None = None
        self.setFormatter(
            ShanghaiFormatter(
                "%(asctime)s %(levelname)s %(name)s %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S%z",
            )
        )

    def _stream_for(self, record: logging.LogRecord) -> TextIO:
        recorded_at = datetime.fromtimestamp(record.created, ASIA_SHANGHAI)
        date_key = (recorded_at.year, recorded_at.month, recorded_at.day)
        if self._stream is not None and self._date_key == date_key:
            return self._stream

        if self._stream is not None:
            self._stream.close()
        path = (
            self.root_dir
            / f"{recorded_at.year:04d}"
            / f"{recorded_at.month:02d}-{recorded_at.day:02d}.log"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        self._stream = path.open("a", encoding="utf-8")
        self._date_key = date_key
        return self._stream

    def emit(self, record: logging.LogRecord) -> None:
        try:
            stream = self._stream_for(record)
            stream.write(self.format(record) + "\n")
            stream.flush()
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        self.acquire()
        try:
            if self._stream is not None:
                self._stream.close()
                self._stream = None
            self._date_key = None
        finally:
            self.release()
        super().close()


class RuntimeFileLogging:
    """Own the handler attachments made for one FastAPI lifespan."""

    def __init__(self, root_dir: Path | str) -> None:
        self.handler = CalendarPathFileHandler(root_dir)
        self._bindings: list[tuple[logging.Logger, int]] = []
        self._attach(logging.getLogger("backend"), ensure_info=True)
        self._attach(logging.getLogger("uvicorn"))
        self._attach(logging.getLogger("uvicorn.access"))

    def _attach(self, target: logging.Logger, *, ensure_info: bool = False) -> None:
        previous_level = target.level
        if ensure_info and target.getEffectiveLevel() > logging.INFO:
            target.setLevel(logging.INFO)
        target.addHandler(self.handler)
        self._bindings.append((target, previous_level))

    def close(self) -> None:
        for target, previous_level in reversed(self._bindings):
            target.removeHandler(self.handler)
            target.setLevel(previous_level)
        self._bindings.clear()
        self.handler.close()


def install_runtime_file_logging(root_dir: Path | str) -> RuntimeFileLogging:
    return RuntimeFileLogging(root_dir)
