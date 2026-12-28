RUN := uv run --locked

.PHONY: help sync check lint format typecheck test hooks

help:
	@echo "make sync      Install locked dependencies"
	@echo "make check     Run Ruff, mypy and pytest with coverage"
	@echo "make format    Fix lint issues and format code"
	@echo "make hooks     Install pre-commit hooks"

sync:
	uv sync --locked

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
