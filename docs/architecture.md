# Configuration and architecture

The CLI and stdio server share a user directory chosen by `platformdirs`. Set `THREADS_MCP_CONFIG_DIR` to the same absolute path in both environments to override the location. This changes the configuration and registry directory. Credentials still use the OS keyring.

| Platform | Default directory |
| --- | --- |
| macOS | `~/Library/Application Support/threads-mcp` |
| Linux | `$XDG_CONFIG_HOME/threads-mcp` or `~/.config/threads-mcp` |
| Windows | `%LOCALAPPDATA%\threads-mcp` |

Create `config.toml` in this directory to override defaults. Restart the client after editing. Timeouts use seconds. Keep credentials out of this file.

```toml
[logging]
level = "WARNING"

[media]
allowed_media_dirs = []
tunnel_timeout = 300

[api]
timeout = 30
max_retries = 3
```

Retry counts range from 0 to 3. Logging levels are DEBUG, INFO, WARNING, ERROR and CRITICAL. Diagnostics go to stderr. Stdout is reserved for MCP while serving. See [media delivery](media.md) before adding directories.

## Runtime

- `main.py` dispatches terminal administration to `cli.py` or starts the Python SDK's FastMCP server in `server.py`. There is no hosted MCP transport.
- `auth.py` manages [credentials and account metadata](accounts.md). It locks shared changes, rereads the registry and replaces `accounts.json` atomically. Additional clients see changes without sharing a selected identity.
- `discovery.py`, `publishing.py`, `moderation.py` and `insights.py` define [typed tools](tools.md). `api.py` sends versioned HTTPX requests. Measurements and post content are fetched on demand.
- `media.py` serves selected local snapshots through a temporary tunnel. No tunnel is required for remote URLs or reading.

See the [glossary](../GLOSSARY.md) and [architecture decisions](adr/).
