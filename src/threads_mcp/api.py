"""Versioned Threads Graph transport."""

import asyncio
import random
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from threads_mcp.config import API as APIConfig
from threads_mcp.config import Settings
from threads_mcp.errors import Problem


@dataclass(frozen=True)
class Authorization:
    token: str = field(repr=False)
    scopes: frozenset[str]
    account: str
    app: str

    def require(self, permission: str) -> None:
        if permission not in self.scopes:
            raise Problem(
                "missing_permission",
                f"Grant {permission} and reconnect with auth add.",
                permission=permission,
                account=self.account,
                app=self.app,
            )


class API:
    def __init__(self, settings: Settings, auth: Authorization):
        self.config = settings.api
        self.auth = auth
        self.account = auth.account

    async def get(self, path: str, **params: Any) -> dict[str, Any]:
        return await self._request("GET", path, params)

    async def post(self, path: str, **params: Any) -> dict[str, Any]:
        return await self._request("POST", path, params)

    async def delete(self, path: str, **params: Any) -> dict[str, Any]:
        return await self._request("DELETE", path, params)

    async def _request(self, method: str, path: str, params: dict[str, Any]) -> dict[str, Any]:
        if not re.fullmatch(r"/?[a-zA-Z0-9_]+(?:/[a-zA-Z0-9_]+)*", path):
            raise Problem("invalid_target", "Use a valid Threads ID.", account=self.account)
        return await graph_request(
            self.config, method, "v1.0/" + path.removeprefix("/"), params, self.auth
        )


async def graph_request(
    config: APIConfig,
    method: str,
    path: str,
    params: dict[str, Any],
    auth: Authorization | None = None,
) -> dict[str, Any]:
    url = "https://graph.threads.com/" + path
    values = {k: v for k, v in params.items() if v is not None}
    headers = {"Authorization": "Bearer " + auth.token} if auth else {}
    context = {"account": auth.account} if auth else {}
    retries = config.max_retries if method == "GET" and path != "refresh_access_token" else 0
    async with httpx.AsyncClient(timeout=config.timeout, headers=headers) as client:
        for attempt in range(retries + 1):
            try:
                result = await client.request(
                    method,
                    url,
                    params=values if method != "POST" else None,
                    data=values if method == "POST" else None,
                )
                try:
                    body = result.json()
                except ValueError:
                    body = None
                error = body.get("error") if isinstance(body, dict) else None
                code = error.get("code") if isinstance(error, dict) else None
                status = result.status_code
                if status == 429 or code in (4, 17, 32, 613, 80004):
                    details: dict[str, Any] = {}
                    retry = result.headers.get("retry-after", "")
                    if retry.isascii() and retry.isdigit() and len(retry) < 12:
                        details["retry_after_seconds"] = int(retry)
                    raise Problem(
                        "rate_limit_exceeded",
                        "Threads request limit reached. Wait for quota to reset.",
                        **context,
                        retryable=True,
                        **details,
                    )
                if auth is None and (status == 401 or code == 190):
                    raise Problem(
                        "revoked",
                        "Token invalid or wrong app. Check auth setup and reconnect with auth add.",
                    )
                if status == 401 or code == 190:
                    raise Problem("invalid_token", "Reconnect this Threads account.", **context)
                if status in (403, 404) or code in (10, 100, 200):
                    raise Problem(
                        "access_denied",
                        "Check the Threads target, visibility and permissions. Conversations require your own post.",
                        **context,
                    )
                if status < 500 and status != 408:
                    if not result.is_success or error is not None:
                        raise Problem(
                            "api_error",
                            "Check Threads parameters, visibility and permissions.",
                            **context,
                        )
                    if isinstance(body, dict):
                        return body
            except httpx.TransportError:
                pass
            if method != "GET":
                raise Problem(
                    "unknown",
                    "Check recent posts or the target before retrying. The write may have succeeded.",
                    **context,
                )
            if attempt < retries:
                await asyncio.sleep(0.1 * 2**attempt * random.uniform(0.8, 1.2))
    raise Problem(
        "unavailable",
        "Threads is unavailable. Try again later.",
        **context,
        retryable=True,
    )
