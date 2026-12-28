"""Test-only isolated credentials and Graph transport for executable tests."""

import getpass
import os
import time
from pathlib import Path

import httpx
import keyring

root = Path(os.environ["THREADS_MCP_CONFIG_DIR"]) / "test-keyring"
root.mkdir(exist_ok=True, parents=True)


def credential(service_name: str, username: str) -> Path:
    if os.environ.get("LOCKED"):
        raise keyring.errors.KeyringLocked("sensitive error")
    return root / (service_name + "-" + username).encode().hex()


def read(service_name: str, username: str) -> str | None:
    path = credential(service_name, username)
    return path.read_text() if path.exists() else None


def write(service_name: str, username: str, password: str) -> None:
    credential(service_name, username).write_text(password)


def remove(service_name: str, username: str) -> None:
    credential(service_name, username).unlink()


async def send(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
    path = request.url.path
    params = request.url.params
    if path == "/refresh_access_token":
        with (root.parent / "refresh.log").open("a") as stream:
            stream.write("renewed\n")
        return httpx.Response(200, json={"access_token": "renewed", "expires_in": 5184000})
    if path == "/v1.0/debug_token":
        token = params["input_token"]
        assert params["access_token"].startswith("TH|")
        return httpx.Response(
            200,
            json={
                "data": {
                    "type": "USER",
                    "is_valid": token != "invalid",
                    "user_id": "42",
                    "expires_at": int(time.time())
                    + {"near": 600, "expired": -1}.get(token, 5184000),
                    "scopes": [
                        "threads_basic",
                        "threads_content_publish",
                        "threads_read_replies",
                        "threads_manage_replies",
                        "threads_manage_insights",
                        "threads_manage_mentions",
                        "threads_keyword_search",
                        "threads_profile_discovery",
                        "threads_delete",
                    ],
                }
            },
        )
    if path == "/v1.0/me" and params.get("fields") == "id,username":
        return httpx.Response(
            200, json={"id": "42", "username": os.getenv("FAKE_USERNAME", "alice")}
        )
    from importlib import import_module

    response = await import_module("fake_threads").respond(request)
    assert isinstance(response, httpx.Response)
    return response


keyring.get_password = read
keyring.set_password = write
keyring.delete_password = remove
getpass.getpass = input  # type: ignore[assignment]
httpx.AsyncHTTPTransport.handle_async_request = send  # type: ignore[method-assign]

if os.environ.get("SIMULATE_TUNNEL"):
    from importlib import import_module

    import_module("fake_threads").simulate_tunnel()
