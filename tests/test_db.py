"""Миграции и подключение к базе."""

from alembic import command
from sqlalchemy import text

from threads_mcp.db import alembic_config, create_engine, create_sessionmaker, migrate


def test_migrations_match_models(database_url: str) -> None:
    migrate(database_url)

    # Падает, если модели разошлись со схемой: забыли `make migration`.
    command.check(alembic_config(database_url))


def test_migrations_roll_back_and_forward(database_url: str) -> None:
    config = alembic_config(database_url)
    migrate(database_url)

    command.downgrade(config, "base")
    command.upgrade(config, "head")


async def test_session_runs_queries(database_url: str) -> None:
    engine = create_engine(database_url)
    try:
        async with create_sessionmaker(engine).begin() as session:
            assert await session.scalar(text("SELECT 1")) == 1
    finally:
        await engine.dispose()


async def test_sqlite_checks_foreign_keys(database_url: str) -> None:
    engine = create_engine(database_url)
    try:
        async with engine.connect() as connection:
            assert await connection.scalar(text("PRAGMA foreign_keys")) == 1
    finally:
        await engine.dispose()
