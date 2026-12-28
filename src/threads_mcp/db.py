"""База данных: движок, сессии, модели SQLAlchemy и миграции Alembic.

Схема меняется только миграциями: модель меняется здесь (или в модуле, импортированном
в `migrations/env.py`), затем `make migration name=...` генерирует миграцию, процесс
применяет её сам при старте (`migrate` в `main`).
"""

from pathlib import Path
from typing import TYPE_CHECKING

from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, event, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

if TYPE_CHECKING:
    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

# Предсказуемые имена ограничений и индексов: по ним Alembic меняет и удаляет их.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Родитель всех моделей: autogenerate сравнивает с базой таблицы из `Base.metadata`."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def create_engine(url: str) -> AsyncEngine:
    """Движок; закрыть через `await engine.dispose()`."""
    database = make_url(url).database
    if database and database != ":memory:":
        # Каталог файла базы (data/ при запуске из репозитория) может ещё не существовать.
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(url)
    event.listen(engine.sync_engine, "connect", _enable_foreign_keys)
    return engine


def _enable_foreign_keys(connection: DBAPIConnection, _record: ConnectionPoolEntry) -> None:
    # SQLite по умолчанию не проверяет внешние ключи, включается на каждое соединение.
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Фабрика сессий: `async with sessions.begin() as session: ...`."""
    return async_sessionmaker(engine, expire_on_commit=False)


def alembic_config(url: str) -> Config:
    """Конфигурация Alembic без pyproject.toml: работает и из установленного пакета."""
    config = Config()
    config.set_main_option("script_location", "threads_mcp:migrations")
    config.attributes["database_url"] = url
    return config


def migrate(url: str) -> None:
    """Доводит схему до последней миграции.

    Синхронная и сама запускает цикл событий: вызывать до `asyncio.run`, не из корутины.
    """
    command.upgrade(alembic_config(url), "head")
