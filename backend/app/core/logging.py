from __future__ import annotations

import json
import logging
import sys


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"time": self.formatTime(record), "level": record.levelname, "logger": record.name,
                 "message": record.getMessage(), **getattr(record, "fields", {})}
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("gitrisk")
    root.handlers, root.propagate = [handler], False
    root.setLevel(logging.INFO)


def log(message: str, level: int = logging.INFO, exc_info: bool = False, **fields) -> None:
    logging.getLogger("gitrisk").log(level, message, extra={"fields": fields}, exc_info=exc_info)
