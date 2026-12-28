import asyncio
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from threads_mcp.api import Authorization
from threads_mcp.auth import Accounts
from threads_mcp.config import Settings


class Graph:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
        from threads_mcp.insights import register

        self.server = FastMCP()
        register(self.server, cast(Accounts, self), Settings(directory=tmp_path))
        self.requests: list[httpx.Request] = []
        self.active = self.peak = 0

        async def send(
            transport: httpx.AsyncHTTPTransport, request: httpx.Request
        ) -> httpx.Response:
            self.requests.append(request)
            self.active += 1
            self.peak = max(self.peak, self.active)
            await asyncio.sleep(0)
            self.active -= 1
            target = request.url.path.split("/")[2]
            if target in ("2", "7"):
                return httpx.Response(403)
            return httpx.Response(
                200,
                json={"data": [{"name": "views", "values": [{"value": len(self.requests) - 1}]}]},
            )

        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)

    async def resolve(self, account: str, app: str | None, permission: str) -> Authorization:
        assert permission == "threads_manage_insights"
        return Authorization("token", frozenset({permission}), account, app or "123")

    async def call(self, name: str, **params: Any) -> dict[str, Any]:
        response = await self.server.call_tool(
            f"get_{name}_insights", dict(account="alex", **params)
        )
        assert isinstance(response, tuple)
        return dict(response[1])


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Graph:
    return Graph(monkeypatch, tmp_path)


async def test_measurements(graph: Graph) -> None:
    first = await graph.call("account", since="2026-01-01", until="2026-01-03")
    assert first["data"] == [{"name": "views", "values": [{"value": 0}]}]
    assert graph.requests[0].url.params["since"] == "2026-01-01"
    assert "likes" in graph.requests[0].url.params["metric"]
    assert (await graph.call("account")) != first
    await graph.call("post", post="1", metrics=["views", "shares"])
    assert graph.requests[-1].url.params["metric"] == "views,shares"
    with pytest.raises(ToolError, match="visibility"):
        await graph.call("post", post="2")
    with pytest.raises(ToolError, match="dates"):
        await graph.call(
            "account", metrics=["followers_count"], since="2026-01-01", until="2026-01-03"
        )
    with pytest.raises(ToolError):
        await graph.call("post", post="3", metrics=["clicks"])
    assert len(graph.requests) == 4


async def test_batch(graph: Graph) -> None:
    result = await graph.call("posts", posts=list("1234567890"))
    assert 1 < graph.peak <= 4
    assert set(result["results"]) == set("13456890")
    assert set(result["errors"]) == {"2", "7"}
    failed = await graph.call("posts", posts=["2", "7"])
    assert failed["results"] == {}
    assert failed["errors"]["2"]["code"] == "access_denied"
