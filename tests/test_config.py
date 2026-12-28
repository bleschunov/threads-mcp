from pathlib import Path

import pytest

from threads_mcp.config import Settings
from threads_mcp.errors import Problem


def test_preferences(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("THREADS_MCP_CONFIG_DIR", str(tmp_path))
    settings = Settings.load()
    assert settings.directory == tmp_path
    assert settings.logging.level == "WARNING"
    assert not settings.media.allowed_media_dirs
    assert settings.media.tunnel_timeout == 300
    assert settings.api.timeout == 30
    assert settings.api.max_retries == 3
    (tmp_path / "config.toml").write_text(
        """[logging]
level = "DEBUG"
[media]
allowed_media_dirs = ["~/Pictures"]
tunnel_timeout = 8
[api]
timeout = 1.5
max_retries = 1
"""
    )
    settings = Settings.load()
    assert settings.logging.level == "DEBUG"
    assert settings.media.allowed_media_dirs == [Path.home() / "Pictures"]
    assert settings.media.tunnel_timeout == 8
    assert settings.api.timeout == 1.5
    assert settings.api.max_retries == 1


@pytest.mark.parametrize(
    "text",
    [
        "[bad",
        "directory='x'",
        "api.max_retries=4",
        "api.timeout=nan",
        "logging.level='no'",
        "media.tunnel_timeout=-1",
        "media.allowed_media_dirs=['relative']",
    ],
)
def test_invalid_preferences(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setenv("THREADS_MCP_CONFIG_DIR", str(tmp_path))
    (tmp_path / "config.toml").write_text(text)
    with pytest.raises(Problem, match="config.toml"):
        Settings.load()
