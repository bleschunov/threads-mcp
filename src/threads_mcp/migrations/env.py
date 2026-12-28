"""Окружение Alembic: подключение к базе и метаданные для autogenerate.

URL базы — из `alembic_config` (процесс, тесты) или из `DATABASE_URL` (команда `alembic`).
"""

import asyncio
from typing import TYPE_CHECKING

from alembic import context

from threads_mcp.config import DatabaseSettings
from threads_mcp.db import Base, create_engine

if TYPE_CHECKING:
    from sqlalchemy import Connection

# Модули с моделями импортируются здесь, иначе autogenerate не увидит их таблицы.

target_metadata = Base.metadata


def _database_url() -> str:
    url = context.config.attributes.get("database_url")
    if isinstance(url, str):
        return url
    return DatabaseSettings().database_url.get_secret_value()


def _configure(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        # SQLite не умеет большинство ALTER TABLE: Alembic пересоздаёт таблицу целиком.
        render_as_batch=connection.dialect.name == "sqlite",
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_online() -> None:
    engine = create_engine(_database_url())
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_configure)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    # `alembic upgrade head --sql`: SQL миграций в stdout, без подключения к базе.
    context.configure(url=_database_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_run_online())
