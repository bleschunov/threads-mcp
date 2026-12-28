"""End-to-end exercise of the installed CLI and concurrent stdio sessions."""

import asyncio
import json
import os
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image


@asynccontextmanager
async def session(env: dict[str, str], log: Path) -> AsyncIterator[ClientSession]:
    params = StdioServerParameters(command="threads-mcp", env=env)
    with log.open("w") as diagnostics:
        async with (
            stdio_client(params, errlog=diagnostics) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            yield client


async def call(client: ClientSession, name: str, **arguments: Any) -> dict[str, Any]:
    result = await client.call_tool(name, arguments)
    assert result.structuredContent, result
    assert result.isError == ("code" in result.structuredContent)
    return result.structuredContent


async def test_complete_workflow(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    env = {
        "THREADS_MCP_CONFIG_DIR": str(root),
        "PYTHONPATH": str(Path(__file__).parent / "fake_meta"),
        "SIMULATE_TUNNEL": "1",
    }
    for command, stdin in [("setup", "123\nprivate-secret\n"), ("add", "private-token\n")]:
        run = subprocess.run(
            ["threads-mcp", "auth", command],
            env={**os.environ, **env},
            input=stdin,
            text=True,
            capture_output=True,
            timeout=20,
        )
        assert run.returncode == 0, run
        assert "private-" not in run.stdout + run.stderr
    (root / "config.toml").write_text(
        f'logging.level="DEBUG"\nmedia.allowed_media_dirs=[{json.dumps(str(root))}]'
    )
    photo = root / "photo.jpg"
    Image.new("RGB", (40, 40)).save(photo)
    local = {"source": str(photo)}
    remote = {"source": "https://cdn.example.org/video.mp4"}
    posts = [
        {"text": "private-caption", "media": [local, remote]},
        {"media": [local]},
        {"text": "continue"},
    ]
    async with session(env, root / "one.log") as a, session(env, root / "two.log") as b:
        for result in await asyncio.gather(call(a, "list_accounts"), call(b, "list_accounts")):
            row = result["accounts"][0]
            assert row["status"] == "active" and "publish_thread" in row["capabilities"]
            assert "private-" not in str(result)
        extra = await a.call_tool(
            "list_accounts", {"access_token": "private-token", "text": "private-caption"}
        )
        assert extra.isError and "private-" not in str(extra)
        tool = next(tool for tool in (await a.list_tools()).tools if tool.name == "list_accounts")
        assert tool.annotations and tool.annotations.readOnlyHint
        invalid = await call(
            a, "publish_thread", account="alice", posts=[*posts, {"text": "private-" * 100}]
        )
        assert invalid["code"] == "invalid_request" and "private-" not in str(invalid)
        assert not (root / "tunnels").exists()
        partial = await call(a, "publish_thread", account="alice", posts=posts)
        assert partial["code"] == "access_denied", partial
        assert partial["failed_index"] == 2 and partial["reply_to"] == "102"
        assert len(partial["published"]) == 2
        [url] = (root / "tunnels").read_text().splitlines()
        async with httpx.AsyncClient(trust_env=False) as client:
            with pytest.raises(httpx.ConnectError):
                await client.get(url)
        resumed = await call(b, "publish_thread", account="alice", posts=posts[2:], reply_to="102")
        assert resumed["published"][0]["id"] == "103"
        conversation = await call(b, "get_conversation", account="alice", post="101")
        assert conversation["items"] == [{"id": "204", "parent_id": "101"}]
        assert (await call(a, "hide_reply", account="alice", reply="204"))["success"]
        insights = await call(a, "get_posts_insights", account="alice", posts=["101", "102", "103"])
        assert set(insights["results"]) == {"101", "102", "103"}
        assert (root / "tunnels").read_text().splitlines() == [url]
    for path in (root / "one.log", root / "two.log"):
        logs = path.read_text()
        assert "private-" not in logs and "trycloudflare" not in logs
