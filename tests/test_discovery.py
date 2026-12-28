from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from threads_mcp.api import Authorization
from threads_mcp.auth import Accounts
from threads_mcp.config import Settings
from threads_mcp.errors import Problem


class Graph:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, directory: Path):
        self.requests: list[httpx.Request] = []
        self.responses: list[Any] = []
        self.settings = Settings(directory=directory)
        self.server = FastMCP()
        self.missing = ""

        async def send(
            transport: httpx.AsyncHTTPTransport, request: httpx.Request
        ) -> httpx.Response:
            self.requests.append(request)
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return (
                response
                if isinstance(response, httpx.Response)
                else httpx.Response(200, json=response)
            )

        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)

    async def resolve(
        self, account: str, app: str | None, permission: str = "threads_basic"
    ) -> Authorization:
        scopes = {permission, "threads_manage_replies", "threads_profile_discovery"} - {
            self.missing
        }
        auth = Authorization("token-" + account, frozenset(scopes), account, app or "123")
        auth.require(permission)
        return auth

    async def call(self, name: str, account: str = "alex", **params: Any) -> dict[str, Any]:
        result = await self.server.call_tool(name, dict(account=account, **params))
        assert isinstance(result, tuple)
        return dict(result[1])


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Graph:
    from threads_mcp.discovery import register

    service = Graph(monkeypatch, tmp_path)
    register(service.server, cast(Accounts, service), service.settings)
    return service


async def test_profile(graph: Graph) -> None:
    graph.responses.extend([{"id": "1", "username": "alex"}, {"username": "sam"}])
    assert (await graph.call("get_profile"))["username"] == "alex"
    assert (await graph.call("get_profile", username="sam"))["username"] == "sam"
    own, public = graph.requests
    assert own.url.path == "/v1.0/me"
    assert public.url.path == "/v1.0/profile_lookup"
    assert public.url.params["username"] == "sam"
    assert public.headers["Authorization"] == "Bearer token-alex"


async def test_retries_and_write_uncertainty(graph: Graph) -> None:
    from threads_mcp.api import API

    api = API(graph.settings, Authorization("secret", frozenset(), "alex", "123"))
    graph.responses.extend(
        [
            httpx.ReadTimeout("private"),
            httpx.Response(500),
            httpx.Response(502),
            {"id": "1"},
            httpx.ReadTimeout("private"),
        ]
    )
    assert (await api.get("me"))["id"] == "1"
    with pytest.raises(Problem) as error:
        await api.post("me/threads_publish", creation_id="75")
    assert error.value.code == "unknown"
    assert len(graph.requests) == 5


@pytest.mark.parametrize(
    ("status", "code"),
    [(429, "rate_limit_exceeded"), (403, "access_denied"), (404, "access_denied")],
)
async def test_inaccessible_target(graph: Graph, status: int, code: str) -> None:
    graph.responses.append(
        httpx.Response(
            status, json={"error": {"message": "PRIVATE"}}, headers={"Retry-After": "42"}
        )
    )
    with pytest.raises(ToolError, match="Threads") as error:
        await graph.call("get_profile", username="sam")
    problem = error.value.__cause__
    assert isinstance(problem, Problem)
    assert problem.code == code
    assert "PRIVATE" not in str(error.value)
    assert problem.details["account"] == "alex"
    if status == 429:
        assert problem.details["retry_after_seconds"] == 42


NEXT = {"next": "https://example.com/?access_token=PRIVATE", "cursors": {"after": "B"}}


async def test_pages_and_permalink(graph: Graph) -> None:
    graph.responses.extend(
        [
            {"data": [{"id": "1"}], "paging": NEXT},
            {"data": [{"id": "2"}], "paging": {"cursors": {"after": "C"}}},
            {"data": [{"id": "2", "shortcode": "M"}]},
            {"id": "2", "text": "one"},
            {"id": "2", "text": "two"},
            httpx.Response(404),
        ]
    )
    page = await graph.call("list_posts")
    assert page == {"items": [{"id": "1"}], "cursor": "B"}
    assert graph.requests[0].url.params["limit"] == "20"
    assert await graph.call("list_posts", cursor=page["cursor"]) == {"items": [{"id": "2"}]}
    assert graph.requests[1].url.params["after"] == "B"
    assert (await graph.call("get_post", post="https://www.threads.com/@sam/post/M?foo=bar"))[
        "text"
    ] == "one"
    assert graph.requests[2].url.path.endswith("/profile_posts")
    assert (await graph.call("get_post", post="2"))["text"] == "two"
    with pytest.raises(ToolError, match="visibility"):
        await graph.call("get_post", post="3")


@pytest.mark.parametrize("mode", ["keyword", "tag"])
@pytest.mark.parametrize("order", ["recent", "top"])
async def test_search(graph: Graph, mode: str, order: str) -> None:
    graph.responses.append({"data": []})
    options = {} if (mode, order) == ("keyword", "recent") else {"mode": mode, "order": order}
    assert await graph.call("search_posts", query="tea", **options) == {"items": []}
    params = graph.requests[0].url.params
    assert (params["q"], params["search_type"], params["search_mode"]) == (
        "tea",
        order.upper(),
        mode.upper(),
    )
    with pytest.raises(ToolError):
        await graph.call("search_posts", query="tea", mode="bad")
    graph.missing = "threads_keyword_search"
    with pytest.raises(ToolError, match="Grant"):
        await graph.call("search_posts", query="tea")
    assert len(graph.requests) == 1


async def test_mentions(graph: Graph) -> None:
    graph.responses.extend(
        [{"data": [{"id": "5", "username": "bob"}], "paging": NEXT}, {"data": []}]
    )
    first = await graph.call("list_mentions")
    assert first["items"][0]["username"] == "bob"
    assert await graph.call("list_mentions", account="bob", cursor=first["cursor"]) == {"items": []}
    assert graph.requests[1].url.params["after"] == "B"
    assert [r.headers["Authorization"] for r in graph.requests] == [
        "Bearer token-alex",
        "Bearer token-bob",
    ]


def reply(post: str, parent: str, username: str = "alex") -> dict[str, Any]:
    return {"id": post, "username": username, "replied_to": {"id": parent}}


async def test_conversation(graph: Graph) -> None:
    direct = [reply("2", "1"), reply("3", "1", "bob")]
    graph.responses.extend(
        [{"data": direct}, {"data": direct, "paging": NEXT}, {"data": [reply("4", "2")]}]
    )
    assert len((await graph.call("list_replies", post="1"))["items"]) == 2
    first = await graph.call("get_conversation", post="1")
    second = await graph.call("get_conversation", post="1", cursor=first["cursor"])
    assert graph.requests[0].url.path == "/v1.0/1/replies"
    assert graph.requests[2].url.path == "/v1.0/1/conversation"
    assert second["items"][0]["parent_id"] == "2"


@pytest.mark.parametrize(
    ("last", "status", "ids"),
    [
        ("2", "complete", ["1", "2", "4"]),
        ("1", "ambiguous", ["1"]),
        ("7", "incomplete", ["1", "2"]),
    ],
)
async def test_thread(graph: Graph, last: str, status: str, ids: list[str]) -> None:
    graph.responses.extend(
        [
            {"id": "1", "username": "alex"},
            {"data": [reply("3", "1", "bob"), reply("4", last)], "paging": NEXT},
            {"data": [reply("2", "1")]},
        ]
    )
    result = await graph.call("get_thread", post="1")
    assert result["status"] == status
    assert [p["id"] for p in result["items"]] == ids


@pytest.fixture
def moderation(graph: Graph) -> Graph:
    from threads_mcp.moderation import register

    register(graph.server, cast(Accounts, graph), graph.settings)
    return graph


async def test_delete(moderation: Graph) -> None:
    graph = moderation
    tool = next(t for t in await graph.server.list_tools() if t.name == "delete_post")
    assert tool.annotations and tool.annotations.destructiveHint
    graph.responses.extend(
        [{"success": True, "deleted_id": "2"}, httpx.Response(404), httpx.ReadTimeout("private")]
    )
    assert (await graph.call("delete_post", post="2"))["deleted_id"] == "2"
    with pytest.raises(ToolError, match="visibility"):
        await graph.call("delete_post", post="3")
    with pytest.raises(ToolError, match="succeeded"):
        await graph.call("delete_post", post="4")
    with pytest.raises(ToolError):
        await graph.call("delete_post", post=["2", "3"])
    graph.missing = "threads_delete"
    with pytest.raises(ToolError, match="Grant"):
        await graph.call("delete_post", post="5")
    assert [(r.method, r.url.path) for r in graph.requests] == [
        ("DELETE", "/v1.0/" + x) for x in "234"
    ]


async def test_decisions(moderation: Graph) -> None:
    graph = moderation
    graph.responses.extend(
        [
            {"data": [reply("2", "1")], "paging": NEXT},
            *([{"success": True}] * 4),
            httpx.Response(404),
            httpx.ReadTimeout("lost"),
        ]
    )
    assert (await graph.call("list_pending_replies", post="1"))["cursor"] == "B"
    assert graph.requests[0].url.params["approval_status"] == "pending"
    tools = {t.name: t for t in await graph.server.list_tools()}
    for name, expected in [
        ("hide", b"hide=true"),
        ("unhide", b"hide=false"),
        ("approve", b"approve=true"),
        ("ignore", b"approve=false"),
    ]:
        tool = name + "_reply"
        annotations = tools[tool].annotations
        assert annotations and not annotations.readOnlyHint
        assert (await graph.call(tool, reply="2"))["success"]
        assert graph.requests[-1].content == expected
    with pytest.raises(ToolError, match="eligible"):
        await graph.call("hide_reply", reply="4")
    with pytest.raises(ToolError, match="succeeded"):
        await graph.call("approve_reply", reply="5")
    graph.missing = "threads_manage_replies"
    with pytest.raises(ToolError, match="Grant"):
        await graph.call("ignore_reply", reply="5")
    assert len(graph.requests) == 7


async def test_public_permalink_requires_discovery(graph: Graph) -> None:
    graph.missing = "threads_profile_discovery"
    with pytest.raises(ToolError, match="threads_profile_discovery"):
        await graph.call("get_post", post="https://threads.com/@sam/post/Abc")
    assert not graph.requests
