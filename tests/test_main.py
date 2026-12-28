"""Процесс работает, пока его не остановят."""

import asyncio
import os
import signal
from typing import TYPE_CHECKING

import pytest
from pydantic import SecretStr

from threads_mcp.config import Settings
from threads_mcp.main import main, run, serve

if TYPE_CHECKING:
    from pathlib import Path

# Движок подключается лениво: этим тестам база не нужна.
SETTINGS = Settings(
    api_token=SecretStr("secret"),
    database_url=SecretStr("sqlite+aiosqlite:///:memory:"),
    _env_file=None,
)


async def test_run_stops_when_asked() -> None:
    stop = asyncio.Event()
    stop.set()

    async with asyncio.timeout(1):
        await run(SETTINGS, stop)


async def test_sigterm_stops_process() -> None:
    async with asyncio.timeout(1), asyncio.TaskGroup() as group:
        group.create_task(serve(SETTINGS))
        await asyncio.sleep(0)
        os.kill(os.getpid(), signal.SIGTERM)


def test_bad_configuration_exits_with_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("API_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit, match="API_TOKEN"):
        main()
