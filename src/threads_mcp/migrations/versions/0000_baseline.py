"""Пустая схема: точка отсчёта для следующих миграций.

Revision ID: baseline
Revises:
Create Date: 2026-11-20
"""

from collections.abc import Sequence

revision: str = "baseline"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Применить."""


def downgrade() -> None:
    """Откатить."""
