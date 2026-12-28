"""Single-target post deletion and reply moderation."""

from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from threads_mcp.api import API
from threads_mcp.auth import Accounts
from threads_mcp.config import Settings
from threads_mcp.discovery import READ, REPLY_FIELDS, Limit, page, post_id
from threads_mcp.errors import Problem

WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)


def register(server: FastMCP, accounts: Accounts, settings: Settings) -> None:
    @server.tool(annotations=WRITE)
    async def delete_post(account: str, post: str, app: str | None = None) -> dict[str, Any]:
        """Permanently delete exactly one post you own."""
        api = API(settings, await accounts.resolve(account, app, "threads_delete"), account)
        target = await post_id(api, post)
        result = await api.delete(target)
        if result.get("success") is not True or str(result.get("deleted_id", target)) != target:
            raise Problem(
                "unknown", "Check if the target still exists before retrying.", account=account
            )
        return {"success": True, "deleted_id": target}

    @server.tool(annotations=READ)
    async def list_pending_replies(
        account: str,
        post: str,
        limit: Limit = 20,
        cursor: str | None = None,
        app: str | None = None,
    ) -> dict[str, Any]:
        """Page through replies awaiting approval for your post."""
        api = API(settings, await accounts.resolve(account, app, "threads_read_replies"), account)
        target = await post_id(api, post)
        return page(
            await api.get(
                f"{target}/pending_replies",
                approval_status="pending",
                fields=REPLY_FIELDS + ",reply_approval_status",
                after=cursor,
                limit=limit,
            )
        )

    async def change(account: str, app: str | None, reply: str, **decision: bool) -> dict[str, Any]:
        api = API(settings, await accounts.resolve(account, app, "threads_manage_replies"), account)
        target = await post_id(api, reply)
        edge = "manage_reply" if "hide" in decision else "manage_pending_reply"
        try:
            result = await api.post(f"{target}/{edge}", **decision)
        except Problem as exc:
            if exc.code != "access_denied":
                raise
            raise Problem(
                "access_denied",
                "Choose an eligible top-level or pending reply on your own post and verify permissions.",
                account=account,
            ) from None
        if result.get("success") is not True:
            raise Problem(
                "unknown",
                "Check current reply visibility or approval status before retrying.",
                account=account,
            )
        return {"success": True, "reply": target}

    @server.tool(annotations=WRITE)
    async def hide_reply(account: str, reply: str, app: str | None = None) -> dict[str, Any]:
        """Hide one eligible top-level reply to your post."""
        return await change(account, app, reply, hide=True)

    @server.tool(annotations=WRITE)
    async def unhide_reply(account: str, reply: str, app: str | None = None) -> dict[str, Any]:
        """Restore one hidden top-level reply to your post."""
        return await change(account, app, reply, hide=False)

    @server.tool(annotations=WRITE)
    async def approve_reply(account: str, reply: str, app: str | None = None) -> dict[str, Any]:
        """Allow one pending reply to appear on your post."""
        return await change(account, app, reply, approve=True)

    @server.tool(annotations=WRITE)
    async def ignore_reply(account: str, reply: str, app: str | None = None) -> dict[str, Any]:
        """Ignore one pending reply on your post."""
        return await change(account, app, reply, approve=False)
