# Главная команда: `make check` — то же, что гоняет CI.

RUN := uv run --frozen
# Для генерации миграций: пустая база, доведённая до последней миграции.
MIGRATION_DB := data/migration.db

.PHONY: help sync check lint format typecheck test hooks migrate migration

help:
	@echo "make sync      — поставить зависимости (с dev)"
	@echo "make check     — ruff, mypy, тесты с порогом покрытия"
	@echo "make format    — отформатировать и автоисправить"
	@echo "make hooks     — установить pre-commit хуки"
	@echo "make migrate   — применить миграции к базе из DATABASE_URL"
	@echo "make migration name=add_users — сгенерировать миграцию по моделям"

sync:
	uv sync --frozen

check: lint typecheck test

lint: sync
	$(RUN) ruff check .
	$(RUN) ruff format --check .

format: sync
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

typecheck: sync
	$(RUN) mypy

test: sync
	$(RUN) pytest --cov --cov-report=term-missing

hooks: sync
	$(RUN) pre-commit install

migrate: sync
	$(RUN) alembic upgrade head

migration: sync
	@test -n "$(name)" || (echo "Нужно имя: make migration name=add_users" && exit 1)
	rm -f $(MIGRATION_DB)
	DATABASE_URL=sqlite+aiosqlite:///$(MIGRATION_DB) $(RUN) alembic upgrade head
	DATABASE_URL=sqlite+aiosqlite:///$(MIGRATION_DB) $(RUN) alembic revision --autogenerate -m "$(name)"
	rm -f $(MIGRATION_DB)
