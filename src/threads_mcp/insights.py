"""Live account and post measurements."""

import asyncio
from datetime import date
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from threads_mcp.api import API
from threads_mcp.auth import Accounts
from threads_mcp.config import Settings
from threads_mcp.discovery import READ, post_id
from threads_mcp.errors import Problem

Primary = Literal["views", "likes", "replies", "reposts", "quotes"]
AccountMetrics = Annotated[
    list[Primary | Literal["clicks", "followers_count", "follower_demographics"]],
    Field(min_length=1),
]
PostMetrics = Annotated[list[Primary | Literal["shares"]], Field(min_length=1)]
DEFAULT = "views,likes,replies,reposts,quotes"


async def measurements(api: API, path: str, metrics: str, **params: Any) -> dict[str, Any]:
    result = await api.get(path, metric=metrics, **params)
    if not isinstance(result.get("data"), list):
        raise Problem(
            "invalid_response",
            "Threads returned invalid measurements. Retry later.",
            account=api.account,
            retryable=True,
        )
    return {"data": result["data"]}


async def single(api: API, post: str, metrics: PostMetrics | None) -> dict[str, Any]:
    target = await post_id(api, post)
    return await measurements(api, f"{target}/insights", ",".join(metrics) if metrics else DEFAULT)


def register(server: FastMCP, accounts: Accounts, settings: Settings) -> None:
    async def client(account: str, app: str | None) -> API:
        return API(
            settings, await accounts.resolve(account, app, "threads_manage_insights"), account
        )

    @server.tool(annotations=READ)
    async def get_account_insights(
        account: str,
        metrics: AccountMetrics | None = None,
        since: date | None = None,
        until: date | None = None,
        breakdown: Literal["country", "city", "age", "gender"] | None = None,
        app: str | None = None,
    ) -> dict[str, Any]:
        """Read account metrics. Supply both dates or neither. Demographics require a breakdown."""
        selected = metrics or []
        if (since is None) != (until is None) or (
            since
            and until
            and (
                since >= until
                or since < date(2024, 4, 13)
                or {"followers_count", "follower_demographics"}.intersection(selected)
            )
        ):
            raise Problem(
                "invalid_period",
                "Provide ordered dates from 2024-04-13 onward, omitting dates for follower metrics.",
                account=account,
            )
        if ("follower_demographics" in selected) != (breakdown is not None):
            raise Problem(
                "invalid_breakdown",
                "Provide one breakdown only with follower_demographics.",
                account=account,
            )
        return await measurements(
            await client(account, app),
            "me/threads_insights",
            ",".join(selected) if selected else DEFAULT,
            since=since,
            until=until,
            breakdown=breakdown,
        )

    @server.tool(annotations=READ)
    async def get_post_insights(
        account: str, post: str, metrics: PostMetrics | None = None, app: str | None = None
    ) -> dict[str, Any]:
        """Read lifetime metrics for an eligible post."""
        return await single(await client(account, app), post, metrics)

    @server.tool(annotations=READ)
    async def get_posts_insights(
        account: str,
        posts: Annotated[list[str], Field(min_length=1)],
        metrics: PostMetrics | None = None,
        app: str | None = None,
    ) -> dict[str, Any]:
        """Read lifetime insights concurrently. Results and errors are keyed by post reference."""
        api = await client(account, app)
        results: dict[str, Any] = {}
        errors: dict[str, Any] = {}
        pending = iter(dict.fromkeys(posts))
        rate_limit: Problem | None = None

        async def worker() -> None:
            nonlocal rate_limit
            for post in pending:
                if rate_limit is not None:
                    errors[post] = rate_limit.as_dict()
                    continue
                try:
                    results[post] = await single(api, post, metrics)
                except Problem as error:
                    errors[post] = error.as_dict()
                    if error.code == "rate_limit_exceeded":
                        rate_limit = error

        await asyncio.gather(*(worker() for _ in range(4)))
        return {"results": results, "errors": errors}
