"""Threads profiles and post discovery."""

import re
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from threads_mcp.api import API
from threads_mcp.auth import Accounts
from threads_mcp.config import Settings
from threads_mcp.errors import Problem

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)
PUBLIC = "threads_profile_discovery"

Limit = Annotated[int, Field(ge=1, le=100)]
POST_FIELDS = "id,username,text,timestamp,permalink,shortcode,media_type,media_url,children,alt_text,has_replies"
REPLY_FIELDS = "id,username,text,timestamp,permalink,media_type,media_url,has_replies,replied_to"


def page(payload: dict[str, Any]) -> dict[str, Any]:
    items = payload.get("data")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise Problem(
            "invalid_response", "Threads returned an invalid page. Retry later.", retryable=True
        )
    result = {"items": items}
    paging = payload.get("paging") or {}
    if paging.get("next") and (after := paging.get("cursors", {}).get("after")):
        result["cursor"] = after
    return result


async def post_id(api: API, post: str) -> str:
    if re.fullmatch("[0-9]+", post):
        return post
    match = re.fullmatch(
        r"https://(?:www\.)?threads\.(?:com|net)/@([A-Za-z0-9._]+)/post/([\w-]+)/?(?:[?#].*)?",
        post,
        re.ASCII,
    )
    if match:
        username, code = match.groups()
        own = username.lower() == api.account.lstrip("@").lower()
        if not own:
            api.auth.require(PUBLIC)
        cursor = None
        for _ in range(5):
            data = page(
                await api.get(
                    "me/threads" if own else "profile_posts",
                    username=None if own else username,
                    fields="id,shortcode",
                    limit=100,
                    after=cursor,
                )
            )
            for item in data["items"]:
                if item.get("shortcode") == code and re.fullmatch("[0-9]+", str(item.get("id"))):
                    return str(item["id"])
            cursor = data.get("cursor")
            if not cursor:
                break
    raise Problem(
        "unresolved_post",
        "Supply a numeric post ID or a recent accessible https://www.threads.com/@username/post/code permalink.",
        account=api.account,
    )


def register(server: FastMCP, accounts: Accounts, settings: Settings) -> None:
    async def client(account: str, app: str | None, permission: str = "threads_basic") -> API:
        return API(settings, await accounts.resolve(account, app, permission))

    @server.tool(annotations=READ)
    async def get_profile(
        account: str, username: str | None = None, app: str | None = None
    ) -> dict[str, Any]:
        """Read the connected account or an eligible public profile by exact username."""
        if username is not None:
            return await (await client(account, app, PUBLIC)).get(
                "profile_lookup", username=username
            )
        return await (await client(account, app)).get(
            "me",
            fields="id,username,name,threads_profile_picture_url,threads_biography,is_verified",
        )

    @server.tool(annotations=READ)
    async def list_posts(
        account: str,
        username: str | None = None,
        limit: Limit = 20,
        cursor: str | None = None,
        app: str | None = None,
    ) -> dict[str, Any]:
        """Page through your posts or an eligible public profile's posts."""
        api = await client(account, app, PUBLIC if username is not None else "threads_basic")
        return page(
            await api.get(
                "profile_posts" if username is not None else "me/threads",
                username=username,
                fields=POST_FIELDS,
                limit=limit,
                after=cursor,
            )
        )

    @server.tool(annotations=READ)
    async def get_post(account: str, post: str, app: str | None = None) -> dict[str, Any]:
        """Read one accessible post by numeric ID or recent /@username/post/code permalink."""
        api = await client(account, app)
        return await api.get(await post_id(api, post), fields=POST_FIELDS + ",replied_to")

    @server.tool(annotations=READ)
    async def search_posts(
        account: str,
        query: Annotated[str, Field(min_length=1)],
        mode: Literal["keyword", "tag"] = "keyword",
        order: Literal["recent", "top"] = "recent",
        limit: Limit = 20,
        cursor: str | None = None,
        app: str | None = None,
    ) -> dict[str, Any]:
        """Search public posts by keyword or topic tag."""
        api = await client(account, app, "threads_keyword_search")
        return page(
            await api.get(
                "keyword_search",
                q=query,
                search_mode=mode.upper(),
                search_type=order.upper(),
                fields=POST_FIELDS,
                limit=limit,
                after=cursor,
            )
        )

    @server.tool(annotations=READ)
    async def list_mentions(
        account: str, limit: Limit = 20, cursor: str | None = None, app: str | None = None
    ) -> dict[str, Any]:
        """Read public mentions of the connected account."""
        api = await client(account, app, "threads_manage_mentions")
        return page(await api.get("me/mentions", fields=POST_FIELDS, limit=limit, after=cursor))

    async def replies(
        api: API, target: str, edge: str, limit: int, cursor: str | None
    ) -> dict[str, Any]:
        result = page(
            await api.get(f"{target}/{edge}", fields=REPLY_FIELDS, limit=limit, after=cursor)
        )
        for item in result["items"]:
            parent = item.pop("replied_to", None)
            item["parent_id"] = parent.get("id") if isinstance(parent, dict) else parent
            if edge == "replies" and not item["parent_id"]:
                item["parent_id"] = target
        return result

    @server.tool(annotations=READ)
    async def list_replies(
        account: str,
        post: str,
        limit: Limit = 20,
        cursor: str | None = None,
        app: str | None = None,
    ) -> dict[str, Any]:
        """Read direct replies to your own post."""
        api = await client(account, app, "threads_read_replies")
        return await replies(api, await post_id(api, post), "replies", limit, cursor)

    @server.tool(annotations=READ)
    async def get_conversation(
        account: str,
        post: str,
        limit: Limit = 20,
        cursor: str | None = None,
        app: str | None = None,
    ) -> dict[str, Any]:
        """Read flat direct and nested replies to your own post with parent_id links."""
        api = await client(account, app, "threads_read_replies")
        return await replies(api, await post_id(api, post), "conversation", limit, cursor)

    @server.tool(annotations=READ)
    async def get_thread(account: str, post: str, app: str | None = None) -> dict[str, Any]:
        """Follow the starting author's replies, stopping at gaps or ambiguous branches."""
        api = await client(account, app, "threads_read_replies")
        target = await post_id(api, post)
        root = await api.get(target, fields=POST_FIELDS)
        author = root.get("username")
        if not author or root.get("id") != target:
            return {"items": [root], "status": "incomplete"}
        cursor = None
        seen: set[str] = set()
        all_posts = {target: root}
        status = "complete"
        children: dict[str, list[dict[str, Any]]] = {}
        while True:
            result = await replies(api, target, "conversation", 100, cursor)
            for item in result["items"]:
                key = item.get("id")
                parent = item.get("parent_id")
                if not key or not parent or not item.get("username"):
                    status = "incomplete"
                    continue
                if key in all_posts:
                    continue
                all_posts[key] = item
                if item["username"] == author:
                    children.setdefault(parent, []).append(item)
            cursor = result.get("cursor")
            if not cursor:
                break
            if cursor in seen:
                status = "incomplete"
                break
            seen.add(cursor)
        if children.keys() - all_posts.keys():
            status = "incomplete"
        chain = [root]
        while options := children.get(chain[-1]["id"]):
            if len(options) > 1:
                status = "ambiguous"
                break
            chain.append(options[0])
        return {"items": chain, "status": status}
