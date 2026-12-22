"""Logging setup. With COMI_LOG_JSON=true each line is one JSON object with
the request ID, so API and worker logs can be searched together in a log
service. The ID travels with every task the request queues (see
comi_worker.telemetry), and a scheduled task uses its own ID instead."""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import datetime, timezone

from comi_core.settings import Settings

request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)


def fields(**values: object) -> dict[str, dict[str, object]]:
    """``extra=`` for a log call: searchable keys on the JSON line. Never pass
    secrets, email addresses or page content."""
    return {"fields": {k: v for k, v in values.items() if v is not None}}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = dict(getattr(record, "fields", None) or {})
        entry.update({
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        })
        rid = request_id.get()
        if rid:
            entry["request_id"] = rid
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure(settings: Settings) -> None:
    if not settings.log_json:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    # Uvicorn installs its own text handlers; send its messages through ours.
    # Its access lines are replaced by the API's own (route, duration, request ID).
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers[:] = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    # One line per outbound request would log every competitor URL twice.
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)
