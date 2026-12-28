# Keep a local account registry without SQLite

The CLI and MCP server must discover connected accounts across sessions. Because `keyring` lacks a portable way to enumerate entries, we keep tokens in the system credential store and nonsecret account metadata in `accounts.json`.

The small registry lets us drop SQLite, SQLAlchemy, Alembic and aiosqlite from the template. Concurrent CLI and server processes must coordinate updates to the file and credentials.
