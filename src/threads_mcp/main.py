"""Точка входа: читает настройки, настраивает логи и запускает процесс."""

import asyncio
import logging
import signal
import sys

from threads_mcp.config import ConfigError, Settings
from threads_mcp.db import create_engine, migrate
from threads_mcp.log import configure_logging

logger = logging.getLogger(__name__)


async def run(settings: Settings, stop: asyncio.Event) -> None:
    """Работает, пока не выставлен `stop`. Здесь собираются адаптеры и ядро."""
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        # Адаптерам передаётся фабрика сессий: db.create_sessionmaker(engine).
        logger.info(
            "Процесс запущен",
            extra={
                "event": "started",
                "log_level": settings.log_level,
                "database": engine.dialect.name,
            },
        )
        async with asyncio.TaskGroup():
            # tg.create_task(...) — фоновые задачи процесса.
            await stop.wait()
    finally:
        await engine.dispose()
    logger.info("Процесс остановлен", extra={"event": "stopped"})


async def serve(settings: Settings) -> None:
    """Запускает `run` и останавливает его по SIGINT или SIGTERM."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for number in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(number, stop.set)
    await run(settings, stop)


def main() -> None:
    """Читает настройки, применяет миграции и запускает процесс.

    `docker stop` завершает процесс штатно.
    """
    try:
        settings = Settings.load()
    except ConfigError as error:
        sys.exit(f"Ошибка конфигурации: {error}")
    configure_logging(level=settings.log_level)
    migrate(settings.database_url.get_secret_value())
    asyncio.run(serve(settings))
