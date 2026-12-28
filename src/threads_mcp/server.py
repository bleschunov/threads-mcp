"""Typed tools served locally over stdio."""

import json
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError

from threads_mcp import discovery, insights, moderation, publishing
from threads_mcp.auth import Accounts
from threads_mcp.config import Settings
from threads_mcp.errors import Problem


class ThreadsServer(FastMCP[None]):
    # FastMCP's annotation omits the CallToolResult form supported by the SDK.
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        try:
            tool = next((tool for tool in await self.list_tools() if tool.name == name), None)
            if not tool or arguments.keys() - tool.inputSchema["properties"].keys():
                raise Problem(
                    "invalid_request", "Use a listed tool and only its documented arguments."
                )
            return await super().call_tool(name, arguments)
        except Exception as exc:
            # FastMCP wraps application and validation errors in ToolError.
            cause = exc.__cause__ or exc
            if isinstance(cause, Problem):
                problem = cause
            elif isinstance(cause, ValidationError) or not exc.__cause__:
                problem = Problem(
                    "invalid_request", "Check the tool name and arguments against the tool schema."
                )
            else:
                problem = Problem(
                    "internal_error", "Tool failed. Check account status and configuration."
                )
            data = problem.as_dict()
            return CallToolResult(
                isError=True,
                structuredContent=data,
                content=[TextContent(type="text", text=json.dumps(data))],
            )


def create_server(settings: Settings, accounts: Accounts) -> FastMCP[None]:
    server = ThreadsServer("threads-mcp", log_level=settings.logging.level)

    @server.tool(annotations=discovery.READ)
    async def list_accounts() -> dict[str, Any]:
        """Verify connected accounts and list their usernames, apps, status and capabilities."""
        return {"accounts": await accounts.verify()}

    discovery.register(server, accounts, settings)
    publishing.register(server, accounts, settings)
    moderation.register(server, accounts, settings)
    insights.register(server, accounts, settings)
    return server
