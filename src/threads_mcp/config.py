"""Настройки процесса из окружения и необязательного файла `.env`."""

from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigError(Exception):
    """В окружении нет пригодной конфигурации."""


class DatabaseSettings(BaseSettings):
    """Подключение к базе: его читают и процесс, и Alembic из командной строки.

    Поле читается из переменной окружения с тем же именем в верхнем регистре
    (`database_url` из `DATABASE_URL`). Переменная окружения важнее строки в `.env`.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    database_url: SecretStr = SecretStr("sqlite+aiosqlite:///data/app.db")
    """URL SQLAlchemy, драйвер aiosqlite. Путь после `///` — от рабочего каталога."""


class Settings(DatabaseSettings):
    """Всё, что процессу нужно знать до старта."""

    api_token: Annotated[SecretStr, Field(min_length=1)]
    """Пример секрета: SecretStr не попадает в repr и логи."""
    log_level: str = "INFO"

    @classmethod
    def load(cls, env_file: Path | None = Path(".env")) -> Self:
        """Читает настройки; ошибка называет все непригодные переменные.

        Args:
            env_file: Файл `.env` помимо окружения, `None` — без файла.

        Raises:
            ConfigError: Обязательная переменная отсутствует, пуста или имеет неверный вид.
        """
        try:
            return cls(_env_file=env_file)
        except ValidationError as error:
            names = sorted({str(problem["loc"][0]).upper() for problem in error.errors()})
            message = f"непригодные переменные окружения: {', '.join(names)}"
            raise ConfigError(message) from None
