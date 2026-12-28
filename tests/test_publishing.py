import asyncio
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

import httpx
import pytest
from mcp.types import CallToolResult

from threads_mcp.api import Authorization
from threads_mcp.auth import Accounts
from threads_mcp.config import Settings
from threads_mcp.server import create_server


class Author(Accounts):
    denied = ""

    async def resolve(
        self, account: str, app: str | None, permission: str = "threads_basic"
    ) -> Authorization:
        scopes = {permission, "threads_manage_replies", "threads_profile_discovery"} - {self.denied}
        auth = Authorization("token-" + account, frozenset(scopes), account, app or "123")
        auth.require(permission)
        return auth


class Publisher:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        settings = Settings(directory=tmp_path)
        self.accounts = Author(settings)
        self.server = create_server(settings, self.accounts)
        self.responses: list[Any] = []
        self.writes: list[dict[str, str]] = []
        self.delay_permalink = False
        self.paths: list[str] = []

        async def send(
            transport: httpx.AsyncHTTPTransport, request: httpx.Request
        ) -> httpx.Response:
            self.paths.append(request.url.path)
            if request.url.path == "/v1.0/1" and self.delay_permalink:
                await asyncio.sleep(0.25)
            if request.method == "POST":
                self.writes.append(dict(parse_qsl(request.content.decode())))
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            if isinstance(response, httpx.Response):
                return response
            return httpx.Response(200, json=response)

        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)

    async def call(self, name: str = "publish_post", **params: Any) -> dict[str, Any]:
        result = await self.server.call_tool(name, dict(account="alex", **params))
        if isinstance(result, CallToolResult):
            assert result.isError and result.structuredContent
            return result.structuredContent
        assert isinstance(result, tuple)
        return dict(result[1])


@pytest.fixture
def publisher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Publisher:
    return Publisher(tmp_path, monkeypatch)


def published(post: str) -> list[dict[str, str]]:
    return [
        {"id": "9"},
        {"status": "FINISHED"},
        {"id": post},
        {"permalink": "https://threads.com/" + post},
    ]


async def test_text(publisher: Publisher) -> None:
    publisher.responses.extend(published("1"))
    result = await publisher.call(text="Hello", topic_tag="News", reply_control="everyone")
    assert result == {"id": "1", "permalink": "https://threads.com/1"}
    assert publisher.writes == [
        {"media_type": "TEXT", "text": "Hello", "topic_tag": "News", "reply_control": "everyone"},
        {"creation_id": "9"},
    ]
    assert publisher.paths == ["/v1.0/me/threads", "/v1.0/9", "/v1.0/me/threads_publish", "/v1.0/1"]
    tool = next(t for t in await publisher.server.list_tools() if t.name == "publish_post")
    assert tool.annotations and tool.annotations.readOnlyHint is False


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"text": " "},
        {"text": "a" * 501},
        {"text": "😉" * 126},
        {"text": "hi", "topic_tag": "A.B"},
        {"text": "hi", "topic_tag": "&"},
        {"text": "hi", "topic_tag": "x" * 51},
        {"text": "hi", "reply_control": "bad"},
        {"text": " ".join(f"https://x.com/{i}" for i in range(6))},
    ],
)
async def test_invalid(publisher: Publisher, params: dict[str, Any]) -> None:
    assert (await publisher.call(**params))["code"] == "invalid_request"
    assert not publisher.paths


async def test_missing_permission(publisher: Publisher) -> None:
    publisher.accounts.denied = "threads_content_publish"
    assert (await publisher.call(text="test"))["code"] == "missing_permission"
    assert not publisher.paths


@pytest.mark.parametrize("status", ["PUBLISHED", "FINISHED"])
@pytest.mark.parametrize("response", [httpx.ReadTimeout("lost"), {}, {"id": []}])
async def test_uncertain_publish(publisher: Publisher, status: str, response: object) -> None:
    publisher.responses.extend(
        [
            {"id": "9"},
            {"status": "FINISHED"},
            response,
            {"status": status},
            {"id": "1"},
            {"permalink": "link"},
        ]
    )
    result = await publisher.call(text="ok")
    if status == "PUBLISHED":
        assert result == {"id": "1", "permalink": "link"}
        assert publisher.writes[-2:] == [{"creation_id": "9"}] * 2
    else:
        assert result["code"] == "unknown"
        assert len(publisher.writes) == 2


@pytest.mark.parametrize("kind", ["IMAGE", "VIDEO"])
async def test_remote_media(publisher: Publisher, kind: str) -> None:
    url = (
        "https://cdn.example.org/photo.png"
        if kind == "IMAGE"
        else "https://cdn.example.org/movie.mp4?download=1"
    )
    publisher.responses.extend(published("1"))
    result = await publisher.call(media=[{"source": url, "alt_text": "scene"}])
    assert result["id"] == "1"
    assert publisher.writes[0] == {
        "media_type": kind,
        f"{kind.lower()}_url": url,
        "alt_text": "scene",
    }


async def test_mixed_media(publisher: Publisher) -> None:
    publisher.responses.extend(
        [{"id": "1"}, {"status": "FINISHED"}, {"id": "2"}, {"status": "FINISHED"}, *published("3")]
    )
    result = await publisher.call(
        text="ok",
        media=[
            {"source": "https://cdn.example.org/1.mov"},
            {"source": "https://cdn.example.org/2.jpeg"},
        ],
    )
    assert result["id"] == "3"
    assert publisher.writes[0]["is_carousel_item"] == "true"
    assert publisher.writes[2] == {"media_type": "CAROUSEL", "children": "1,2", "text": "ok"}


async def test_media_processing_failed(publisher: Publisher) -> None:
    publisher.responses.extend([{"id": "1"}, {"status": "ERROR", "error_message": "secret"}])
    result = await publisher.call(media=[{"source": "https://cdn.example.org/photo.png"}])
    assert result["code"] == "processing_failed"
    assert "secret" not in str(result)
    assert len(publisher.writes) == 1


def quota(posts: int = 10, replies: int = 10) -> dict[str, Any]:
    return {
        "data": [
            {
                "quota_usage": 250 - posts,
                "config": {"quota_total": 250, "quota_duration": 86400},
                "reply_quota_usage": 1000 - replies,
                "reply_config": {"quota_total": 1000, "quota_duration": 86400},
            }
        ]
    }


async def test_limits(publisher: Publisher) -> None:
    publisher.responses.extend(
        [quota(1, 0), {"data": []}, httpx.Response(429, json={}, headers={"Retry-After": "13"})]
    )
    limits = await publisher.call("get_publishing_limits")
    assert limits["posts"] == {"usage": 249, "quota": 250, "remaining": 1}
    assert limits["replies"]["remaining"] == 0
    unavailable = await publisher.call("get_publishing_limits")
    assert unavailable["posts"] is None
    limited = await publisher.call("get_publishing_limits")
    assert limited["code"] == "rate_limit_exceeded"
    assert limited["retry_after_seconds"] == 13
    assert not publisher.writes


@pytest.mark.parametrize(
    "available,code",
    [
        (quota(0, 10), "quota_exhausted"),
        (quota(1, 1), "quota_exhausted"),
        ({"data": []}, "quota_unavailable"),
    ],
)
async def test_thread_capacity(publisher: Publisher, available: dict[str, Any], code: str) -> None:
    publisher.responses.append(available)
    result = await publisher.call("publish_thread", posts=[{"text": "ok"}] * 3)
    assert result["code"] == code and not publisher.writes


@pytest.mark.parametrize(
    "last",
    [
        {"text": "a" * 501},
        {"media": [{"source": "https://x.com/file.invalid"}]},
        {"media": [{"source": "https://x.com/a.jpg"}] * 21},
        {"reply_control": "invalid", "text": "text"},
    ],
)
async def test_invalid_last_item(publisher: Publisher, last: dict[str, Any]) -> None:
    result = await publisher.call("publish_thread", posts=[{"text": "ok"}, last])
    assert result["code"] == "invalid_request" and not publisher.paths


async def test_resume_partial_thread(publisher: Publisher) -> None:
    publisher.responses.extend(
        [quota(), *published("1"), *published("2"), *published("3"), httpx.Response(403, json={})]
    )
    result = await publisher.call("publish_thread", posts=[{"text": str(i)} for i in range(5)])
    assert result["failed_index"] == 3
    assert result["published"] == [
        {"id": i, "permalink": "https://threads.com/" + i} for i in "123"
    ]
    assert result["reply_to"] == "3"
    assert [item.get("reply_to_id") for item in publisher.writes[::2]] == [None, "1", "2", "3"]
    publisher.responses.extend([quota(0, 2), *published("4"), *published("5")])
    result = await publisher.call(
        "publish_thread", posts=[{"text": "3"}, {"text": "4"}], reply_to="3"
    )
    assert result["published"][-1]["id"] == "5"
    assert publisher.writes[-4]["reply_to_id"] == "3"


async def test_thread_requires_reply_permission(publisher: Publisher) -> None:
    publisher.accounts.denied = "threads_manage_replies"
    result = await publisher.call("publish_thread", posts=[{"text": "a"}] * 2)
    assert result["code"] == "missing_permission" and not publisher.writes


@pytest.mark.parametrize(
    "name,field", [("reply_to_post", "reply_to_id"), ("quote_post", "quote_post_id")]
)
async def test_target(publisher: Publisher, name: str, field: str) -> None:
    publisher.responses.extend(published("42"))
    assert (await publisher.call(name, post="17", text="ok"))["id"] == "42"
    assert publisher.writes[0][field] == "17"


async def test_repost(publisher: Publisher) -> None:
    publisher.responses.extend([{"id": "456"}, httpx.ReadTimeout("lost")])
    assert (await publisher.call("repost", post="123"))["id"] == "456"
    assert (await publisher.call("repost", post="987"))["code"] == "unknown"
    assert publisher.paths == ["/v1.0/123/repost", "/v1.0/987/repost"]


async def test_expired_media_deadline(publisher: Publisher) -> None:
    publisher.accounts.settings.media.tunnel_timeout = 0.025
    publisher.responses.extend([{"id": "1"}, {"status": "IN_PROGRESS"}])
    result = await publisher.call(media=[{"source": "https://cdn.example.org/1.mp4"}])
    assert result["code"] == "processing_timeout" and len(publisher.writes) == 1


async def test_deadline_covers_entire_thread(publisher: Publisher) -> None:
    publisher.delay_permalink = True
    publisher.accounts.settings.media.tunnel_timeout = 0.2
    publisher.responses.extend([quota(), *published("1"), *published("2")])
    posts = [{"media": [{"source": "https://cdn.example.org/1.mp4"}]}] * 2
    result = await publisher.call("publish_thread", posts=posts)
    assert result["code"] == "processing_timeout"
    assert result["failed_index"] == 1 and result["reply_to"] == "1"


@pytest.mark.parametrize(
    "source",
    [
        "https://localhost/image.jpg",
        "https://127.0.0.1/image.jpg",
        "https://user:pass@example.org/image.jpg",
        "https://example.org:invalid/image.jpg",
        "https://example.org:65536/image.jpg",
        "https://example.org\\@evil.com/image.jpg",
    ],
)
async def test_reject_invalid_public_media(publisher: Publisher, source: str) -> None:
    result = await publisher.call(media=[{"source": source}])
    assert result["code"] == "invalid_request"
    assert not publisher.paths


async def test_lost_permalink_preserves_confirmed_post(publisher: Publisher) -> None:
    publisher.responses.extend([*published("1")[:-1], httpx.Response(403, json={})])
    result = await publisher.call(text="ok")
    assert result == {"id": "1", "permalink": None}
    assert len(publisher.writes) == 2


async def test_inspect_limits_without_reply_permissions(publisher: Publisher) -> None:
    publisher.accounts.denied = "threads_manage_replies"
    publisher.responses.append(quota())
    result = await publisher.call("get_publishing_limits")
    assert result["posts"]["remaining"] == 10 and result["replies"] is None


async def test_reply_checks_both_grants_once(
    publisher: Publisher, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    import keyring

    credentials: dict[str, str] = {}
    monkeypatch.setattr(
        keyring, "set_password", lambda service, key, value: credentials.__setitem__(key, value)
    )
    monkeypatch.setattr(keyring, "get_password", lambda service, key: credentials.get(key))
    accounts = Accounts(publisher.accounts.settings)
    inspect = [
        {
            "data": {
                "is_valid": True,
                "expires_at": int(time.time()) + 5184000,
                "scopes": ["threads_content_publish", "threads_manage_replies"],
            }
        },
        {"id": "10", "username": "alex"},
    ]
    publisher.responses.extend([*inspect, *inspect, *published("1")])
    await accounts.setup("123", "secret")
    await accounts.add("123", "token")
    publisher.paths.clear()
    publisher.server = create_server(accounts.settings, accounts)
    result = await publisher.call("reply_to_post", post="17", text="reply")
    assert publisher.paths.count("/v1.0/debug_token") == 1
    assert result["id"] == "1"


async def test_missing_container_id_preserves_progress(publisher: Publisher) -> None:
    publisher.responses.extend([quota(), *published("1"), {}])
    result = await publisher.call("publish_thread", posts=[{"text": "ok"}] * 2)
    assert result["failed_index"] == 1 and result["reply_to"] == "1"
    assert result["published"][0]["id"] == "1"
    assert len(publisher.writes) == 3


async def test_throttled_permalink_stops_before_next_post(publisher: Publisher) -> None:
    publisher.responses.extend(
        [
            quota(),
            *published("1")[:-1],
            httpx.Response(429, headers={"Retry-After": "9"}),
            *published("2"),
        ]
    )
    result = await publisher.call("publish_thread", posts=[{"text": "ok"}] * 2)
    assert result["retry_after_seconds"] == 9
    assert result["failed_index"] == 1 and result["reply_to"] == "1"
    assert result["published"] == [{"id": "1", "permalink": None}]
    assert len(publisher.writes) == 2
