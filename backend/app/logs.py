"""One JSON object per log line when LOG_FORMAT=json, for log collectors."""
import json
import logging
import os
from datetime import datetime, timezone

from . import audit


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
                 "level": record.levelname, "logger": record.name,
                 "message": record.getMessage()}
        if audit.correlation_id.get():
            entry["correlation_id"] = audit.correlation_id.get()
        if thread_id := getattr(record, "thread_id", None):
            entry["thread_id"] = thread_id
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def setup():
    if os.getenv("LOG_FORMAT") != "json":
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    for name in ("uvicorn", "uvicorn.access", "langgate"):
        logger = logging.getLogger(name)
        logger.handlers = [handler]
        logger.propagate = False
    logging.getLogger("langgate").setLevel(logging.INFO)
