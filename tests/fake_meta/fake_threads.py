"""Test-only Meta and cloudflared substitutes for real stdio sessions."""

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx

root = Path(os.environ["THREADS_MCP_CONFIG_DIR"])
local = ""
launch = asyncio.create_subprocess_exec
lookup = shutil.which


def simulate_tunnel() -> None:
    async def start(*args: str, **kwargs: Any) -> asyncio.subprocess.Process:
        global local
        assert args[1] == "tunnel"
        local = args[args.index("--url") + 1]
        assert local.startswith("http://127.0.0.1:")
        with (root / "tunnels").open("a") as stream:
            print(local, file=stream)
        return await launch(
            sys.executable,
            "-I",
            "-c",
            'import time;print("https://test.trycloudflare.com",flush=True);time.sleep(90)',
            **kwargs,
        )

    def which(name: str, *args: Any, **kwargs: Any) -> str | None:
        return sys.executable if name == "cloudflared" else lookup(name, *args, **kwargs)

    shutil.which = which  # type: ignore[assignment]
    asyncio.create_subprocess_exec = start  # type: ignore[assignment]


async def respond(request: httpx.Request) -> httpx.Response:
    path = request.url.path.removeprefix("/v1.0/")
    params = dict(parse_qsl(request.content.decode()))
    assert request.headers["Authorization"] == "Bearer private-token"
    counter = root / "published"
    count = int(counter.read_text()) if counter.exists() else 0
    if path == "me/threads_publishing_limit":
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "quota_usage": 1,
                        "config": {"quota_total": 250},
                        "reply_quota_usage": 0,
                        "reply_config": {"quota_total": 1000},
                    }
                ]
            },
        )
    if path == "me/threads":
        kind = params["media_type"]
        if kind == "IMAGE":
            url = urlsplit(params["image_url"])
            assert url.hostname == "test.trycloudflare.com"
            with httpx.Client(trust_env=False) as client:
                image = await asyncio.to_thread(client.get, local + url.path)
            assert image.status_code == 200 and image.content.startswith(b"\xff\xd8")
        if kind == "VIDEO":
            assert params["video_url"] == "https://cdn.example.org/video.mp4"
        if "is_carousel_item" not in params and count:
            assert params["reply_to_id"] == str(100 + count)
        if count == 2 and not (root / "interrupted").exists():
            (root / "interrupted").touch()
            return httpx.Response(403, json={"error": {"message": "private-error"}})
        return httpx.Response(
            200, json={"id": {"IMAGE": "10", "VIDEO": "11", "CAROUSEL": "12", "TEXT": "13"}[kind]}
        )
    if path in {"10", "11", "12", "13"}:
        return httpx.Response(200, json={"status": "FINISHED"})
    if path == "me/threads_publish":
        assert params["creation_id"] == ["12", "10", "13"][count]
        counter.write_text(str(count + 1))
        return httpx.Response(200, json={"id": str(101 + count)})
    if path.isdigit():
        return httpx.Response(200, json={"permalink": "https://threads.com/@alice/post/" + path})
    if path == "101/conversation":
        return httpx.Response(200, json={"data": [{"id": "204", "replied_to": {"id": "101"}}]})
    if path == "204/manage_reply":
        assert params["hide"] == "true"
        return httpx.Response(200, json={"success": True})
    if path.endswith("/insights"):
        return httpx.Response(200, json={"data": [{"name": "views", "values": [{"value": 7}]}]})
    raise AssertionError(path)
