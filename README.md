# Threads MCP

Use Threads from a local MCP client. Choose a connected account by username on every call, browse posts, publish a mixed-media thread, moderate replies and compare insights. Your Meta app credentials stay in your OS keyring. The server runs over stdio and sends requests to the official Threads API.

## Quick start

Use Python 3.12–3.14 on macOS, Linux or Windows with [uv](https://docs.astral.sh/uv/getting-started/installation/) and a working OS keyring. [Register a personal Threads app and obtain a long-lived user token](docs/accounts.md). On Linux, unlock a supported keyring such as Secret Service in the desktop session.

Once the release is on PyPI, install the distribution explicitly. Another package owns the bare name on PyPI.

```sh
uv tool install bleschunov-threads-mcp
threads-mcp auth setup
threads-mcp auth add
threads-mcp auth doctor
```

Before publication, run `uv tool install .` from this checkout instead of the first command. If the executable isn't on PATH, run `uv tool update-shell` and reopen the terminal. To run directly from PyPI without installing the command, use `uvx --from bleschunov-threads-mcp threads-mcp auth setup` and the same prefix for every command, including the server.

Enter the app secret and token only at the hidden terminal prompts. Never include them in client configuration or chat. Use the same OS user and keyring for setup and the MCP client.

## Connect a client

The installed `threads-mcp` command with no arguments starts the server. The client launches it. Choose one setup below and restart the client. Keep client confirmations enabled for publishing, moderation and deletion.

### Claude Code

Register a [local stdio server](https://code.claude.com/docs/en/mcp) and check it with `/mcp`.

```sh
claude mcp add --transport stdio threads -- threads-mcp
```

### Codex

Register the [MCP server](https://developers.openai.com/codex/mcp/) and check the list.

```sh
codex mcp add threads -- threads-mcp
codex mcp list
```

### Claude Desktop and Cursor

Merge this entry into your existing `mcpServers` object, preserving other servers.

```json
{
  "mcpServers": {
    "threads": {
      "command": "threads-mcp",
      "args": []
    }
  }
}
```

- In [Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers), open Settings → Developer → Edit Config to edit `claude_desktop_config.json`. Fully quit and reopen the app.
- For [Cursor](https://cursor.com/docs/context/mcp), use `~/.cursor/mcp.json` for all projects or `.cursor/mcp.json` in a trusted project. Check the server is enabled.

If a GUI cannot find the executable, use the full path from `command -v threads-mcp` on macOS or Linux, or `(Get-Command threads-mcp).Source` in PowerShell. Escape Windows backslashes in JSON. With uvx, set `command` to the absolute path of uvx and `args` to `["--from", "bleschunov-threads-mcp", "threads-mcp"]`.

## First session

Ask the client to run `list_accounts`. Choose an active username and try “Use account alice to show my last five posts and compare views for the two most recent posts.” If a username matches several connections, specify the returned app ID. Check [the tool guide](docs/tools.md) before enabling writes.

Local files are disabled by default. [Media setup](docs/media.md) explains how a temporary public URL exposes each selected file. Public media URLs work without a tunnel.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| No tools | Run `threads-mcp --help`, check the executable path and restart the client. A bare server waiting for stdio is normal. |
| No account or unavailable | Run `threads-mcp auth list` and `threads-mcp auth doctor`. Check keyring access, network and [configuration directory](docs/architecture.md). |
| Expired, revoked or missing permission | Renew the grant in Meta and repeat `threads-mcp auth add`. Check the current username after a rename. |
| Post or conversation inaccessible | Use a numeric ID. Check [visibility and permalink limits](docs/discovery.md). |
| Rate limited | Wait for the reported retry interval or check the publishing quota. |
| Write outcome unknown | Inspect recent posts or reply state before retrying. Preserve all confirmed IDs. |

See [configuration](docs/architecture.md), [contributing](CONTRIBUTING.md), [release verification](docs/release.md), [changes](CHANGELOG.md) and the [MIT license](LICENSE).
