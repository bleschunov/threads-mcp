"""Local registry with credentials held by the system keyring."""

import os
import tempfile
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

import httpx
import keyring
from filelock import AsyncFileLock, Timeout
from pydantic import BaseModel, Field

from threads_mcp.config import Settings
from threads_mcp.errors import Problem

SERVICE = "bleschunov-threads-mcp"


@contextmanager
def credentials() -> Iterator[None]:
    try:
        yield
    except Exception:
        raise Problem(
            "unavailable", "Unlock or configure the system keyring and try again."
        ) from None


class Connection(BaseModel):
    app: str
    id: str
    account: str
    expires_at: int

    @property
    def key(self) -> str:
        return f"{self.app}:{self.id}"


class Registry(BaseModel):
    connections: list[Connection] = Field(default_factory=list)
    apps: list[str] = Field(default_factory=list)

    def save(self, path: Path) -> None:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(self.model_dump_json(indent=2).encode())
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


class Accounts:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.path = settings.directory / "accounts.json"

    @asynccontextmanager
    async def registry(self) -> AsyncIterator[Registry]:
        try:
            async with self.locked() as registry:
                yield registry
        except (OSError, Timeout, ValueError):
            raise Problem(
                "unavailable", "Check accounts.json, file permissions and other clients."
            ) from None

    @asynccontextmanager
    async def locked(self) -> AsyncIterator[Registry]:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        async with AsyncFileLock(str(self.path) + ".lock", timeout=30):
            yield (
                Registry.model_validate_json(self.path.read_bytes())
                if self.path.exists()
                else Registry()
            )

    async def setup(self, app: str, secret: str) -> None:
        if not app.isascii() or not app.isdigit() or not secret:
            raise Problem(
                "invalid_app", "Enter a numeric Threads App ID and a nonempty App Secret."
            )
        async with self.registry() as registry:
            with credentials():
                keyring.set_password(SERVICE, app, secret)
            if app not in registry.apps:
                registry.apps.append(app)
                registry.save(self.path)

    async def apps(self) -> list[str]:
        async with self.registry() as registry:
            return registry.apps

    async def connections(self) -> list[Connection]:
        async with self.registry() as registry:
            return registry.connections

    def password(self, key: str) -> str:
        with credentials():
            value = keyring.get_password(SERVICE, key)
        if not value:
            raise Problem("unavailable", "Missing credentials. Run auth setup or auth add.")
        return value

    async def request(self, path: str, **params: str) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=self.settings.api.timeout) as client:
                result = await client.get(f"https://graph.threads.com/{path}", params=params)
            body = result.json()
            if isinstance(body, dict):
                if result.is_success and "error" not in body:
                    return body
                if result.status_code == 400 or result.status_code == 401:
                    raise Problem(
                        "revoked",
                        "Token invalid or wrong app. Check auth setup and reconnect with auth add.",
                    )
        except (httpx.HTTPError, ValueError):
            pass
        raise Problem("unavailable", "Cannot verify with Meta. Retry auth doctor.", retryable=True)

    async def inspect(self, app: str, token: str) -> tuple[Connection, list[str]]:
        debug = await self.request(
            "v1.0/debug_token", access_token=f"TH|{app}|{self.password(app)}", input_token=token
        )
        data = debug.get("data")
        if not isinstance(data, dict):
            raise Problem("unavailable", "Missing token information from Meta.")
        expiry = data.get("expires_at")
        if isinstance(expiry, int) and expiry <= time.time():
            raise Problem("expired", "Token expired. Reconnect with auth add.")
        if (
            data.get("is_valid") is False
            or data.get("app_id", app) != app
            or data.get("type", "USER") != "USER"
        ):
            raise Problem("revoked", "Token invalid or wrong app. Reconnect with auth add.")
        scopes = data.get("scopes")
        if (
            data.get("is_valid") is not True
            or not isinstance(expiry, int)
            or not isinstance(scopes, list)
            or not all(isinstance(x, str) for x in scopes)
        ):
            raise Problem("unavailable", "Incomplete token information from Meta.")
        profile = await self.request("v1.0/me", access_token=token, fields="id,username")
        if (
            not profile.get("id")
            or not profile.get("username")
            or profile["id"] != data.get("user_id", profile["id"])
        ):
            raise Problem("unavailable", "Unable to confirm the account identity with Meta.")
        return Connection(
            app=app, id=profile["id"], account=profile["username"], expires_at=expiry
        ), scopes

    async def add(self, app: str, token: str) -> Connection:
        async with self.registry() as registry:
            if app not in registry.apps or not token:
                raise Problem(
                    "invalid_app", "Select a registered app and provide a long-lived token."
                )
            connection, _ = await self.inspect(app, token)
            with credentials():
                keyring.set_password(SERVICE, connection.key, token)
            registry.connections = [c for c in registry.connections if c.key != connection.key] + [
                connection
            ]
            registry.save(self.path)
            return connection

    async def remove(self, account: str, app: str | None) -> None:
        async with self.registry() as registry:
            connection = select(registry, account, app)
            with credentials():
                if keyring.get_password(SERVICE, connection.key):
                    keyring.delete_password(SERVICE, connection.key)
            registry.connections.remove(connection)
            registry.save(self.path)

    async def check(
        self, registry: Registry, connection: Connection, *, force: bool = False
    ) -> tuple[str, list[str]]:
        if connection.expires_at <= time.time():
            raise Problem("expired", "Token expired. Reconnect with auth add.")
        token = self.password(connection.key)
        current, scopes = await self.inspect(connection.app, token)
        if current.id != connection.id:
            raise Problem("revoked", "Account identity changed. Reconnect with auth add.")
        if force or current.expires_at - time.time() < 14 * 86400:
            result = await self.request(
                "refresh_access_token", grant_type="th_refresh_token", access_token=token
            )
            replacement = result.get("access_token")
            lifetime = result.get("expires_in")
            if (
                not isinstance(replacement, str)
                or not replacement
                or not isinstance(lifetime, int)
                or lifetime <= 0
            ):
                raise Problem(
                    "unavailable", "Refresh failed. Retry auth doctor or reconnect with auth add."
                )
            with credentials():
                keyring.set_password(SERVICE, connection.key, replacement)
            token = replacement
            current.expires_at = int(time.time()) + lifetime
        if current != connection:
            connection.account = current.account
            connection.expires_at = current.expires_at
            registry.save(self.path)
        return token, scopes

    async def refresh(self, account: str, app: str | None) -> None:
        async with self.registry() as registry:
            connection = select(registry, account, app)
            await self.check(registry, connection, force=True)

    async def resolve(
        self, account: str, app: str | None, permission: str = "threads_basic"
    ) -> str:
        async with self.registry() as registry:
            connection = select(registry, account, app)
            try:
                token, scopes = await self.check(registry, connection)
                if connection.account != account:
                    raise Problem("unknown_account", "The username changed. Check list_accounts.")
                if permission not in scopes:
                    raise Problem(
                        "missing_permission",
                        f"Grant {permission} and reconnect with auth add.",
                        permission=permission,
                    )
                return token
            except Problem as exc:
                exc.details.update(account=account, app=connection.app)
                raise

    async def verify(self) -> list[dict[str, Any]]:
        rows = []
        async with self.registry() as registry:
            for connection in registry.connections:
                row: dict[str, Any] = {"status": "active", "permissions": [], "capabilities": []}
                try:
                    _, scopes = await self.check(registry, connection)
                    row["permissions"] = sorted(scopes)
                    row["capabilities"] = sorted(
                        tool for scope in scopes for tool in CAPABILITIES.get(scope, ())
                    )
                    if {"threads_content_publish", "threads_manage_replies"} <= set(scopes):
                        row["capabilities"].extend(["reply_to_post", "publish_thread"])
                except Problem as exc:
                    row.update(status=exc.code, message=exc.message)
                rows.append({**connection.model_dump(), **row})
        return rows


CAPABILITIES = {
    "threads_basic": ["get_profile", "list_posts", "get_post"],
    "threads_content_publish": [
        "publish_post",
        "get_publishing_limits",
        "quote_post",
        "repost",
    ],
    "threads_delete": ["delete_post"],
    "threads_read_replies": [
        "list_replies",
        "get_conversation",
        "get_thread",
        "list_pending_replies",
    ],
    "threads_manage_replies": [
        "hide_reply",
        "unhide_reply",
        "approve_reply",
        "ignore_reply",
    ],
    "threads_manage_insights": ["get_account_insights", "get_post_insights", "get_posts_insights"],
    "threads_manage_mentions": ["list_mentions"],
    "threads_keyword_search": ["search_posts"],
}


def select(registry: Registry, account: str, app: str | None) -> Connection:
    matches = [
        c for c in registry.connections if c.account == account and (app is None or app == c.app)
    ]
    if len(matches) > 1:
        choices = sorted(c.app for c in matches)
        raise Problem(
            "ambiguous_account", f"Specify app from {', '.join(choices)}.", choices=choices
        )
    if not matches:
        raise Problem("unknown_account", "Check the username and app with list_accounts.")
    return matches[0]
