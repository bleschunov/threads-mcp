import json
import subprocess
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def test_disconnected_server(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("logging.level='DEBUG'")
    params = StdioServerParameters(
        command="threads-mcp", env={"THREADS_MCP_CONFIG_DIR": str(tmp_path)}
    )
    with (tmp_path / "stderr").open("w+") as diagnostics:
        async with (
            stdio_client(params, errlog=diagnostics) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            tools = await client.list_tools()
            assert "list_accounts" in {tool.name for tool in tools.tools}
            response = await client.call_tool("list_accounts", {})
            assert response.structuredContent == {"accounts": []}
            failure = await client.call_tool("unknown-private-input", {})
            assert failure.isError and failure.structuredContent
            assert "unknown-private-input" not in str(failure)
        diagnostics.seek(0)
        logs = diagnostics.read()
        assert logs and "unknown-private-input" not in logs
        assert any(json.loads(line)["level"] == "DEBUG" for line in logs.splitlines())


def test_bad_configuration_exits_with_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("THREADS_MCP_CONFIG_DIR", str(tmp_path))
    (tmp_path / "config.toml").write_text("logging.level='TOPSECRET'")
    result = subprocess.run(["threads-mcp"], capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert not result.stdout
    assert "TOPSECRET" not in result.stderr
    assert "config.toml" in json.loads(result.stderr)["message"]
