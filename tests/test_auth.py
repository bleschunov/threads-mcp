import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import httpx
import pytest


def cli(directory: Path, *args: str, stdin: str = "", error: bool = False, **env: str) -> str:
    executable = shutil.which("threads-mcp")
    assert executable
    result = subprocess.run(
        [executable, "auth", *args],
        input=stdin,
        text=True,
        capture_output=True,
        timeout=20,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).parent / "fake_meta"),
            "THREADS_MCP_CONFIG_DIR": str(directory),
            **env,
        },
    )
    assert (result.returncode != 0) == error, result
    return result.stdout + result.stderr


def test_app_registration(tmp_path: Path) -> None:
    for app, secret in [("123", "old-secret"), ("456", "other-secret"), ("123", "updated-secret")]:
        assert secret not in cli(tmp_path, "setup", stdin=f"{app}\n{secret}\n")
    assert sorted(p.read_text() for p in (tmp_path / "test-keyring").iterdir()) == [
        "other-secret",
        "updated-secret",
    ]
    assert "secret" not in (tmp_path / "accounts.json").read_text()


def test_setup_unavailable(tmp_path: Path) -> None:
    report = cli(tmp_path, "setup", stdin="123\nsecret\n", error=True, LOCKED="1")
    assert "sensitive" not in report and "keyring" in report
    assert "cancel" in cli(tmp_path, "setup", stdin="123\n", error=True)
    assert not (tmp_path / "accounts.json").exists()


def test_connect_and_remove(tmp_path: Path) -> None:
    cli(tmp_path, "setup", stdin="123\nsecret\n")
    assert "invalid" in cli(tmp_path, "add", stdin="invalid\n", error=True)
    assert "alice" in cli(tmp_path, "add", stdin="private-token\n")
    assert "alice" in cli(tmp_path, "list")
    registry = (tmp_path / "accounts.json").read_text()
    assert "private-token" not in registry and "threads_basic" not in registry
    cli(tmp_path, "remove", "alice")
    assert "alice" not in cli(tmp_path, "list")
    assert [p.read_text() for p in (tmp_path / "test-keyring").iterdir()] == ["secret"]


def test_duplicate_and_rename(tmp_path: Path) -> None:
    for app in ("123", "456"):
        cli(tmp_path, "setup", stdin=f"{app}\nsecret\n")
        cli(tmp_path, "add", "--app", app, stdin="user-token\n")
    assert "123, 456" in cli(tmp_path, "remove", "alice", error=True)
    cli(tmp_path, "remove", "alice", "--app", "456")
    rows = json.loads(cli(tmp_path, "doctor", FAKE_USERNAME="bob"))
    assert rows[0]["account"] == "bob" and "publish_post" in rows[0]["capabilities"]
    assert "alice" not in cli(tmp_path, "list")


async def test_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import keyring

    from threads_mcp.auth import Accounts
    from threads_mcp.config import Settings
    from threads_mcp.errors import Problem

    cli(tmp_path, "setup", stdin="123\nsecret\n")
    cli(tmp_path, "add", stdin="private-token\n")
    monkeypatch.setattr(keyring, "get_password", lambda service, key: "private-token")

    async def send(transport: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("debug_token"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "is_valid": True,
                        "expires_at": int(time.time()) + 5184000,
                        "scopes": ["threads_basic"],
                    }
                },
            )
        return httpx.Response(200, json={"id": "42", "username": "bob"})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    accounts = Accounts(Settings(directory=tmp_path))
    with pytest.raises(Problem, match="username"):
        await accounts.resolve("alice", None)
    with pytest.raises(Problem, match="threads_content_publish"):
        await accounts.resolve("bob", None, "threads_content_publish")
    assert await accounts.resolve("bob", "123") == "private-token"


def test_renewal(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    cli(tmp_path, "setup", stdin="123\nsecret\n")
    assert "expired" in cli(tmp_path, "add", stdin="expired\n", error=True)
    cli(tmp_path, "add", stdin="near\n")
    with ThreadPoolExecutor() as workers:
        assert all(
            "active" in result
            for result in workers.map(lambda _: cli(tmp_path, "doctor"), range(2))
        )
    assert (tmp_path / "refresh.log").read_text() == "renewed\n"
    assert "renewed" not in cli(tmp_path, "refresh", "alice")
    assert (tmp_path / "refresh.log").read_text() == "renewed\nrenewed\n"
    assert "unavailable" in cli(tmp_path, "doctor", LOCKED="1")


def test_cli_secret_arguments_never_echo(tmp_path: Path) -> None:
    assert "private-token" not in cli(tmp_path, "add", "--token", "private-token", error=True)
    assert "setup" in cli(tmp_path, "add", error=True)
    assert "numeric" in cli(tmp_path, "setup", stdin="bad\nsecret\n", error=True)
    assert "Check" in cli(tmp_path, "remove", "nobody", error=True)
    (tmp_path / "accounts.json").write_text("sensitive")
    result = cli(tmp_path, "list", error=True)
    assert "accounts.json" in result and "sensitive" not in result


async def test_boundary_and_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import keyring

    from threads_mcp.auth import Accounts
    from threads_mcp.config import Settings
    from threads_mcp.errors import Problem

    now = 1800000000
    monkeypatch.setattr(time, "time", lambda: float(now))
    secrets: dict[str, str] = {}
    monkeypatch.setattr(
        keyring, "set_password", lambda service, key, value: secrets.__setitem__(key, value)
    )
    monkeypatch.setattr(keyring, "get_password", lambda service, key: secrets.get(key))
    responses: dict[str, httpx.Response] = {}
    renewals: list[str] = []

    async def send(transport: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if request.url.path.endswith("debug_token"):
            token = params["input_token"]
            if token in responses:
                return responses[token]
            return httpx.Response(
                200,
                json={
                    "data": {
                        "is_valid": True,
                        "expires_at": 1800000000 + 14 * 86400,
                        "scopes": ["threads_basic"],
                    }
                },
            )
        token = params["access_token"]
        if request.url.path.endswith("refresh_access_token"):
            renewals.append(token)
            return httpx.Response(200, json={"access_token": "fresh", "expires_in": 5184000})
        return httpx.Response(200, json={"id": token, "username": "user" + token})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    accounts = Accounts(Settings(directory=tmp_path))
    await accounts.setup("9", "secret")
    for token in ("1", "2"):
        await accounts.add("9", token)
    assert await accounts.resolve("user1", None) == "1"
    assert renewals == []
    for status, body in [
        ("expired", {"data": {"is_valid": False, "expires_at": now - 1}}),
        ("revoked", {"data": {"is_valid": False}}),
        ("unavailable", {}),
        ("unavailable", {"data": {"is_valid": True}}),
    ]:
        responses["1"] = httpx.Response(200, json=body)
        bad, healthy = await accounts.verify()
        assert bad["status"] == status and healthy["status"] == "active"
        assert healthy["capabilities"] == ["get_post", "get_profile", "list_posts"]
    responses.clear()
    now += 1
    assert await accounts.resolve("user1", None) == "fresh"
    assert renewals == ["1"]
    now += 14 * 86400
    with pytest.raises(Problem, match="expired"):
        await accounts.refresh("user2", None)
    assert renewals == ["1"]
