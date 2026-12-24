"""JSON logs carrying the same identifiers as the traces. Secrets and e-mails are masked."""
import json
import logging
import re
import sys
from datetime import UTC, datetime

from app.context import get_context

_SECRETS = re.compile(
    r"(gsk_|sk-|sk-lf-|pk-lf-|ghp_|github_pat_)[A-Za-z0-9_\-]{6,}|(?<=Bearer )\S+|(?<=://)[^/\s:@]*:[^@\s]+(?=@)"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def redact(text: str) -> str:
    return _EMAIL.sub("[email]", _SECRETS.sub("[secret]", text))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **{k: v for k, v in get_context().ids().items() if v},
            **getattr(record, "data", {}),
        }
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return redact(json.dumps(entry, ensure_ascii=False, default=str))


def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.root.handlers = [handler]
    logging.root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    for name in ("httpx", "httpx2", "mcp"):
        logging.getLogger(name).setLevel(logging.WARNING)


def log(event: str, level: int = logging.INFO, **data: object) -> None:
    """Log an event with structured fields. Never pass message contents here."""
    logging.getLogger("apm").log(level, event, extra={"data": data})
