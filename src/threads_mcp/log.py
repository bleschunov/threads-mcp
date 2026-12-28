"""JSON-логи через stdlib `logging` в stdout: одна запись — одна строка.

Поля передаются через `extra`:

    logger.info("Готово", extra={"event": "job_finished", "job_id": job_id})
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import IO, override

# Атрибуты любой LogRecord; всё остальное пришло через `extra`.
_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """Время, уровень, логгер, сообщение, поля из `extra` и traceback, если есть."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        payload.update(
            {key: value for key, value in vars(record).items() if key not in _STANDARD_ATTRS}
        )
        if record.exc_info:
            payload["traceback"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(*, level: str | int = logging.INFO, stream: IO[str] | None = None) -> None:
    """Настраивает корневой логгер: JSON в stream (по умолчанию stdout)."""
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
