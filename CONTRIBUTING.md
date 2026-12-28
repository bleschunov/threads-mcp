# Contributing

Use Python 3.12–3.14 and [uv](https://docs.astral.sh/uv/getting-started/installation/). From the repository root run the same checks as CI.

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest --cov --cov-report=term-missing
```

On systems with Make, `make check` runs these steps. Use `make format` for automatic fixes. Keep coverage at or above 80%. Exercise user-visible behavior through the CLI, MCP and controlled external responses. Include failure and cancellation cases. Use isolated credentials and temporary directories. Automated tests must never write to a real account.

For pull requests, describe the user-visible change, tests and relevant [architecture decisions](docs/adr/). Keep docs and [release notes](CHANGELOG.md) current. Never include tokens, app secrets, private post bodies or temporary media links in logs or issues.

## Optional live verification

### Read-only smoke test

Follow [account setup](docs/accounts.md) with a dedicated test account and `threads_basic`. Replace `alice` with its username. If several apps share that username, also set `THREADS_MCP_LIVE_APP` to the app ID. Credentials come from the system keyring.

```sh
THREADS_MCP_LIVE=1 THREADS_MCP_LIVE_USERNAME=alice uv run --locked pytest tests/test_live.py
```

This test skips by default and whenever `CI` is set. It runs the installed server over stdio, checks all connected accounts with `list_accounts` and compares the selected identity with `get_profile`. Verification contacts Meta and may update local account metadata or refresh credentials. It creates no posts to clean up.

### Manual publishing and moderation

Only perform these steps manually with a dedicated test account and explicit consent to publish. This makes real posts, consumes quota and may notify people. Keep client confirmation prompts enabled.

1. Follow [account setup](docs/accounts.md). Grant basic, publishing, read and manage replies, insights and delete permissions. Use a second consenting tester to send replies.
2. Run `auth doctor` through the installed executable, then `list_accounts`, `get_profile` and `get_publishing_limits` through your client. Confirm the username and app ID.
3. Use the [tool examples](docs/tools.md) to publish two disposable posts in one thread. Enable approvals on the root if testing pending replies. For mixed media follow the [public exposure warning](docs/media.md) first. Record every confirmed ID.
4. Inspect the conversation and thread. Review a tester reply in the pending queue, approve it, then hide and restore the top-level reply. Compare post measurements via `get_posts_insights`. Metrics may lag.
5. Check actual state after any uncertain outcome. Remove only test posts, one at a time with `delete_post`, starting at the end. Have the second tester clean up their replies. Empty the local allowlist, remove the test connection and revoke the grant in Meta if finished.
