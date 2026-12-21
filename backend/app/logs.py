"""Structured JSON logs. Data values, result rows and SQL text must never be logged."""

import json
import logging
import sys
from contextvars import ContextVar

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
FIELDS = ("user_id", "dataset_id", "question_id", "job_id", "stage", "duration_ms", "status", "method", "path")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {"ts": self.formatTime(record), "level": record.levelname, "msg": record.getMessage(),
                 "request_id": request_id.get()}
        entry.update({f: getattr(record, f) for f in FIELDS if hasattr(record, f)})
        if record.exc_info and record.exc_info[1]:
            # Type and frames only: exception messages can contain cell values.
            frames = []
            tb = record.exc_info[2]
            while tb:
                code = tb.tb_frame.f_code
                frames.append(f"{code.co_filename[-40:]}:{tb.tb_lineno} {code.co_name}")
                tb = tb.tb_next
            entry["exception"] = type(record.exc_info[1]).__name__
            entry["frames"] = frames[-8:]
        return json.dumps(entry, default=str)


def setup(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("datasense")
    logger.handlers = [handler]
    logger.setLevel(level.upper())
    logger.propagate = False
