"""JSON-логи."""

import io
import json
import logging

from threads_mcp.log import configure_logging


def test_record_is_one_json_line_with_extra_fields() -> None:
    stream = io.StringIO()
    configure_logging(stream=stream)

    logging.getLogger("test").info("Готово", extra={"event": "done", "job_id": 7})

    line = json.loads(stream.getvalue())
    assert line["message"] == "Готово"
    assert line["level"] == "info"
    assert line["event"] == "done"
    assert line["job_id"] == 7


def test_exception_carries_traceback() -> None:
    stream = io.StringIO()
    configure_logging(stream=stream)

    try:
        raise ValueError("boom")  # noqa: TRY301, EM101
    except ValueError:
        logging.getLogger("test").exception("Упало")

    assert "ValueError: boom" in json.loads(stream.getvalue())["traceback"]
