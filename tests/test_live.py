"""Manual, read-only check with an already connected Threads account."""

import asyncio
import os

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check_profile(username: str, app: str | None) -> bool:
    directory = os.getenv("THREADS_MCP_CONFIG_DIR")
    env = {"THREADS_MCP_CONFIG_DIR": directory} if directory else {}
    params = StdioServerParameters(command="threads-mcp", env=env)
    with open(os.devnull, "w") as diagnostics:
        async with (
            stdio_client(params, errlog=diagnostics) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            listing = await client.call_tool("list_accounts", {})
            if listing.isError or not listing.structuredContent:
                return False
            matches = [
                row
                for row in listing.structuredContent["accounts"]
                if row["account"] == username and (not app or row["app"] == app)
            ]
            if len(matches) != 1 or matches[0]["status"] != "active":
                return False
            args = {"account": username}
            if app:
                args["app"] = app
            profile = await client.call_tool("get_profile", args)
            data = profile.structuredContent or {}
            return (
                not profile.isError
                and data.get("username") == username
                and data.get("id") == matches[0]["id"]
            )


@pytest.mark.skipif(
    "CI" in os.environ or os.getenv("THREADS_MCP_LIVE") != "1",
    reason="Manual live verification only",
)
async def test_live_connected_profile() -> None:
    username = os.getenv("THREADS_MCP_LIVE_USERNAME")
    if not username:
        pytest.fail("Set THREADS_MCP_LIVE_USERNAME.", pytrace=False)
    # Keep MCP responses, diagnostics and transport exceptions out of the test report.
    try:
        async with asyncio.timeout(120):
            success = await check_profile(username, os.getenv("THREADS_MCP_LIVE_APP"))
    except Exception:
        success = False
    if not success:
        pytest.fail(
            "Live profile verification failed. Check auth doctor and app selection.", pytrace=False
        )
