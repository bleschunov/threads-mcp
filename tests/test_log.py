import io
import json
import logging

from threads_mcp.log import configure_logging


def test_json_logging_never_includes_payloads() -> None:
    stream = io.StringIO()
    root = logging.getLogger()
    original, level = root.handlers[:], root.level
    try:
        configure_logging(stream=stream)
        root.info("skip")
        root.warning("secret")
        assert json.loads(stream.getvalue())["level"] == "WARNING"
        configure_logging(level="DEBUG", stream=stream)
        root.debug("https://temporary.example/%s", "token")
        try:
            raise ValueError("secret")
        except ValueError:
            root.exception("post body")
        assert [json.loads(line)["level"] for line in stream.getvalue().splitlines()] == [
            "WARNING",
            "DEBUG",
            "ERROR",
        ]
        for private in ["post body", "temporary", "secret", "token"]:
            assert private not in stream.getvalue()
    finally:
        root.handlers = original
        root.setLevel(level)
