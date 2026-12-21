import json
import logging
from datetime import datetime, timezone


class SafeJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        fields = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "event": getattr(record, "event", "application"),
        }
        for key in ("request_id", "route", "status", "duration_ms", "component"):
            if hasattr(record, key):
                fields[key] = getattr(record, key)
        return json.dumps(fields, separators=(",", ":"))


def configure_logging(level: str) -> logging.Logger:
    logger = logging.getLogger("yoshitha")
    handler = logging.StreamHandler()
    handler.setFormatter(SafeJsonFormatter())
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.setLevel(level)
    return logger
