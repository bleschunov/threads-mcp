## Проверки

`make check` — ruff, mypy, pytest с порогом покрытия 80%. Перед коммитом он должен быть зелёным.

## База

Схема — только через Alembic: изменил модели → `make migration name=...` → прочитал и поправил
миграцию. Таблицы не создаются через `metadata.create_all`, применённые миграции не
редактируются. Подробности — README, раздел «База и миграции».

## Agent skills

### Issue tracker

Issues and specs are local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.
