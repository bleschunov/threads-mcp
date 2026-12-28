# threads-mcp

Каркас MCP-сервера для Threads на Python 3.14. При запуске сервис применяет
миграции SQLite и ждёт сигнала остановки. Подключение к Threads и инструменты
MCP пока не реализованы.

## Быстрый старт

Установите [uv](https://docs.astral.sh/uv/) и выполните в корне проекта

```bash
API_TOKEN=local-demo uv run --frozen threads-mcp
```

Для проверки запуска достаточно тестового значения `API_TOKEN`.
Остановить процесс можно через Ctrl+C.

Для запуска через Docker скопируйте `.env.example` в `.env`, задайте
`API_TOKEN=local-demo` и выполните `docker compose up --build`.

## Разработка

```
make sync     # uv sync: зависимости и dev-инструменты
make hooks    # pre-commit
make check    # ruff, mypy, pytest + покрытие — то же, что в CI
make format
```

## База и миграции

SQLite через SQLAlchemy (async, aiosqlite). В контейнере база — `/data/app.db` в томе `app-data`,
при `uv run` — `data/app.db`.

Схема меняется только миграциями Alembic (`src/threads_mcp/migrations/`):

1. Поменять модели (`Base` в `src/threads_mcp/db.py`; модели из других модулей
   импортировать в `migrations/env.py`).
2. `make migration name=add_users` — Alembic сравнит модели со схемой и запишет миграцию
   в `migrations/versions/`. Её нужно прочитать и поправить: autogenerate не видит
   переименований и не переносит данные.
3. `make check` — тест `test_migrations_match_models` падает, если миграцию забыли.

Процесс применяет миграции сам при старте. Вручную: `make migrate` (база из `DATABASE_URL`),
откат — `uv run alembic downgrade -1`.

## CI

GitHub Actions запускает `make check` и сборку Docker-образа при пуше в
`main` и для pull request. Для публикации образа в GHCR запустите
workflow CI вручную из ветки `main`.
