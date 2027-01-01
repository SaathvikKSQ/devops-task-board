"""Prometheus metrics and JSON logs."""

import json
import logging
import sys
from datetime import datetime, timezone

from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter(
    "http_requests_total", "HTTP requests", ["method", "route", "status"]
)
HTTP_DURATION = Histogram(
    "http_request_duration_seconds",
    "Time to answer an HTTP request",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
TASK_OPERATIONS = Counter(
    "task_operations_total", "Successful task changes", ["operation"]
)
TASK_FAILURES = Counter(
    "task_operation_failures_total", "Failed task changes", ["operation", "reason"]
)
DATABASE_ERRORS = Counter(
    "database_connection_errors_total",
    "Times the database could not be reached or did not answer in time",
)

# Start every series at 0, so the first event counts as an increase.
for _operation in ("create", "complete", "reopen", "delete"):
    TASK_OPERATIONS.labels(_operation)
for _operation, _reasons in {
    "create": ("invalid", "database"),
    "update": ("invalid", "not_found", "database"),
    "delete": ("not_found", "database"),
}.items():
    for _reason in _reasons:
        TASK_FAILURES.labels(_operation, _reason)


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Extra details come from extra={"fields": {...}}."""

    def format(self, record):
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "event": "log",
            "message": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def configure_logging():
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
