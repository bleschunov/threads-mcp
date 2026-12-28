"""Общие фикстуры."""

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def database_url(tmp_path: Path) -> str:
    """Пустая база SQLite в файле, своя у каждого теста."""
    return f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
