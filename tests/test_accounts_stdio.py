"""Mixed connection states through the installed CLI and MCP server."""

import os
import subprocess
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def test_list_accounts_isolates_failed_connections(tmp_path: Path) -> None:
    env = {
        "THREADS_MCP_CONFIG_DIR": str(tmp_path.resolve()),
        "PYTHONPATH": str(Path(__file__).parent / "fake_meta"),
    }
    for app in ("101", "102", "103", "104"):
        for args, stdin in [
            (["setup"], f"{app}\nprivate-secret\n"),
            (["add", "--app", app], f"private-{app}\n"),
        ]:
            subprocess.run(
                ["threads-mcp", "auth", *args],
                env={**os.environ, **env},
                input=stdin,
                text=True,
                capture_output=True,
                check=True,
                timeout=20,
            )

    # Change the simulated grants after successful authorization.
    for entry in (tmp_path / "test-keyring").iterdir():
        match entry.read_text():
            case "private-101":
                entry.write_text("expired")
            case "private-102":
                entry.write_text("invalid")
            case "private-103":
                entry.unlink()

    params = StdioServerParameters(command="threads-mcp", env={**env, "FAKE_USERNAME": "bob"})
    async with (
        stdio_client(params) as (reader, writer),
        ClientSession(reader, writer) as client,
    ):
        await client.initialize()
        result = await client.call_tool("list_accounts", {})
        assert not result.isError and result.structuredContent
        assert "private-" not in str(result)
        rows = result.structuredContent["accounts"]
        assert len(rows) == 4
        assert {row["app"]: row["status"] for row in rows} == {
            "101": "expired",
            "102": "revoked",
            "103": "unavailable",
            "104": "active",
        }
        for row in rows:
            if row["app"] == "104":
                assert row["account"] == "bob"
                assert "threads_basic" in row["permissions"]
                assert "get_profile" in row["capabilities"]
            else:
                assert row["account"] == "alice"
                assert row["permissions"] == row["capabilities"] == []

        ambiguous = await client.call_tool("get_profile", {"account": "alice"})
        assert ambiguous.isError and ambiguous.structuredContent
        assert ambiguous.structuredContent["code"] == "ambiguous_account"
        assert sorted(ambiguous.structuredContent["choices"]) == ["101", "102", "103"]
        stale = await client.call_tool("get_profile", {"account": "alice", "app": "104"})
        assert stale.isError and stale.structuredContent
        assert stale.structuredContent["code"] == "unknown_account"
        assert "private-" not in str((ambiguous, stale))
