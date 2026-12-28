"""Настройки процесса из окружения."""

import pytest

from threads_mcp.config import ConfigError, Settings


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("API_TOKEN", "LOG_LEVEL", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_settings_are_read_from_environment(environment: pytest.MonkeyPatch) -> None:
    environment.setenv("API_TOKEN", "secret")

    settings = Settings.load(env_file=None)

    assert settings.api_token.get_secret_value() == "secret"
    assert "secret" not in repr(settings)
    assert settings.database_url.get_secret_value().startswith("sqlite+aiosqlite://")


def test_missing_variable_is_named(environment: pytest.MonkeyPatch) -> None:
    del environment

    with pytest.raises(ConfigError, match="API_TOKEN"):
        Settings.load(env_file=None)
