"""Publish via Meta's two-stage container API."""

import asyncio
import ipaddress
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlsplit

import regex
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, model_validator

from threads_mcp.api import API
from threads_mcp.auth import Accounts
from threads_mcp.config import Settings
from threads_mcp.discovery import READ, post_id
from threads_mcp.errors import Problem
from threads_mcp.media import delivery

WRITE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)
ReplyControl = Literal[
    "everyone", "accounts_you_follow", "mentioned_only", "parent_post_author_only", "followers_only"
]
Result = dict[str, Any]


class Media(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1)
    alt_text: str | None = Field(default=None, max_length=1000)

    def remote_kind(self) -> str | None:
        if Path(self.source).is_absolute() or self.source.startswith("~/"):
            return None
        parsed = urlsplit(self.source)
        host = parsed.hostname
        if (
            parsed.scheme not in {"http", "https"}
            or not host
            or parsed.port == 0
            or "\\" in self.source
            or parsed.username is not None
            or parsed.password is not None
            or any(c.isspace() for c in self.source)
        ):
            raise ValueError("Use an absolute local path or a public media URL.")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host or host.endswith((".localhost", ".local")):
                raise ValueError("Use a public media URL.") from None
        else:
            if not address.is_global:
                raise ValueError("Use a public media URL.")
        suffix = Path(parsed.path).suffix.lower()
        if suffix in {".jpg", ".jpeg", ".png"}:
            return "IMAGE"
        if suffix in {".mp4", ".mov"}:
            return "VIDEO"
        raise ValueError("Use a JPEG, PNG, MOV or MP4 URL.")

    @model_validator(mode="after")
    def check_source(self) -> Self:
        self.remote_kind()
        return self


class Post(BaseModel):
    media: list[Media] = Field(default_factory=list, max_length=20)
    model_config = ConfigDict(extra="forbid")
    text: str | None = None
    topic_tag: str | None = None
    reply_control: ReplyControl | None = None
    enable_reply_approvals: bool | None = None

    @model_validator(mode="after")
    def validate_post(self) -> Self:
        text = self.text or ""
        if not self.media and not text.strip():
            raise ValueError("Provide text or media.")
        length = sum(
            len(g.encode()) if regex.search(r"\p{Emoji_Presentation}|\uFE0F|\u20E3", g) else 1
            for g in regex.findall(r"\X", text)
        )
        if length > 500:
            raise ValueError("Limit text to 500 characters.")
        if len(set(regex.findall(r"(?i)\b(?:https?://|www\.)\S+", text))) > 5:
            raise ValueError("Limit text to five links.")
        tag = self.topic_tag
        if tag is not None and (not tag.strip() or len(tag) > 50 or "." in tag or "&" in tag):
            raise ValueError("Use a topic of 1–50 characters without periods or ampersands.")
        return self


def confirmed_id(response: Result, account: str) -> str:
    identifier = response.get("id")
    if not isinstance(identifier, str) or not identifier.isascii() or not identifier.isdigit():
        raise Problem("unknown", "Check recent posts before retrying.", account=account)
    return identifier


async def prepare(api: API, **params: Any) -> str:
    response = await api.post("me/threads", **params)
    creation_id = confirmed_id(response, api.account)
    while True:
        status = (await api.get(creation_id, fields="status,error_message")).get("status")
        if status == "FINISHED":
            return creation_id
        if status != "IN_PROGRESS":
            raise Problem(
                "processing_failed", "Check the media and try again.", account=api.account
            )
        await asyncio.sleep(2)


async def publish(
    api: API,
    post: Post,
    delivered: dict[str, tuple[str, str]],
    deadline: float,
    reply_to: str | None = None,
    quote: str | None = None,
) -> Result:
    parts = []
    for media in post.media:
        url, kind = delivered.get(media.source, (media.source, media.remote_kind() or ""))
        parts.append({"media_type": kind, f"{kind.lower()}_url": url, "alt_text": media.alt_text})
    params = post.model_dump(exclude_none=True, exclude={"media"})
    if quote:
        params["quote_post_id"] = quote
    if reply_to:
        params["reply_to_id"] = reply_to
    try:
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError
        async with asyncio.timeout_at(deadline):
            if len(parts) > 1:
                children = [await prepare(api, **part, is_carousel_item=True) for part in parts]
                params.update(media_type="CAROUSEL", children=",".join(children))
            elif parts:
                params.update(parts[0])
            else:
                params.update(media_type="TEXT")
            creation_id = await prepare(api, **params)
    except TimeoutError:
        raise Problem(
            "processing_timeout",
            "Media processing timed out. Check the file and configured timeout.",
            account=api.account,
        ) from None

    async def publication_id() -> str:
        response = await api.post("me/threads_publish", creation_id=creation_id)
        return confirmed_id(response, api.account)

    try:
        identifier = await publication_id()
    except Problem as exc:
        if exc.code != "unknown":
            raise
        # Meta documents retrieving the existing ID this way only after PUBLISHED.
        try:
            state = await api.get(creation_id, fields="status")
            if state.get("status") != "PUBLISHED":
                raise exc
            identifier = await publication_id()
        except Problem:
            raise exc from None
    return {"id": identifier, "permalink": None}


async def permalink(api: API, result: Result, *, more_posts: bool = False) -> None:
    try:
        details = await api.get(result["id"], fields="permalink")
        result["permalink"] = details.get("permalink")
    except Problem as exc:
        if exc.code == "rate_limit_exceeded":
            if more_posts:
                raise
            result["warning"] = exc.as_dict()


async def limits(api: API, replies: bool) -> Result:
    fields = "quota_usage,config"
    if replies:
        fields += ",reply_quota_usage,reply_config"
    rows = (await api.get("me/threads_publishing_limit", fields=fields)).get("data")
    row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}

    def capacity(prefix: str) -> dict[str, int] | None:
        usage = row.get(prefix + "quota_usage")
        config = row.get(prefix + "config")
        total = config.get("quota_total") if isinstance(config, dict) else None
        if type(usage) is not int or type(total) is not int or min(usage, total) < 0:
            return None
        return {"usage": usage, "quota": total, "remaining": max(0, total - usage)}

    return {"posts": capacity(""), "replies": capacity("reply_") if replies else None}


def local_sources(posts: list[Post]) -> list[str]:
    return list(
        dict.fromkeys(
            media.source for post in posts for media in post.media if media.remote_kind() is None
        )
    )


def register(server: FastMCP[None], accounts: Accounts, settings: Settings) -> None:
    async def client(account: str, app: str | None) -> API:
        auth = await accounts.resolve(account, app, "threads_content_publish")
        return API(settings, auth)

    async def single(
        account: str,
        app: str | None,
        text: str | None,
        media: list[Media] | None,
        topic_tag: str | None,
        reply_control: ReplyControl | None,
        enable_reply_approvals: bool | None,
        reply_to: str | None = None,
        quote: str | None = None,
    ) -> Result:
        item = Post(
            text=text,
            media=media or [],
            topic_tag=topic_tag,
            reply_control=reply_control,
            enable_reply_approvals=enable_reply_approvals,
        )
        api = await client(account, app)
        if reply_to is not None:
            api.auth.require("threads_manage_replies")
            reply_to = await post_id(api, reply_to)
        if quote is not None:
            quote = await post_id(api, quote)
        deadline = asyncio.get_running_loop().time() + settings.media.tunnel_timeout
        async with delivery(settings, local_sources([item])) as delivered:
            result = await publish(api, item, delivered, deadline, reply_to, quote)
            await permalink(api, result)
            return result

    @server.tool(annotations=WRITE)
    async def publish_post(
        account: str,
        text: str | None = None,
        media: list[Media] | None = None,
        topic_tag: str | None = None,
        reply_control: ReplyControl | None = None,
        enable_reply_approvals: bool | None = None,
        app: str | None = None,
    ) -> Result:
        """Publish a post on the selected account."""
        return await single(
            account, app, text, media, topic_tag, reply_control, enable_reply_approvals
        )

    @server.tool(annotations=READ)
    async def get_publishing_limits(account: str, app: str | None = None) -> Result:
        """Inspect usage, quota and remaining capacity. Null means unavailable."""
        api = await client(account, app)
        return await limits(api, "threads_manage_replies" in api.auth.scopes)

    @server.tool(annotations=WRITE)
    async def publish_thread(
        account: str, posts: list[Post], reply_to: str | None = None, app: str | None = None
    ) -> Result:
        """Publish ordered posts. Resume with the remaining items and the last confirmed reply_to ID."""
        if not posts:
            raise Problem("invalid_request", "Provide at least one post.")
        api = await client(account, app)
        parent = await post_id(api, reply_to) if reply_to is not None else None
        roots = int(parent is None)
        replies = len(posts) - roots
        if replies:
            api.auth.require("threads_manage_replies")
        quotas = await limits(api, bool(replies))
        for category, required in (("posts", roots), ("replies", replies)):
            if not required:
                continue
            capacity = quotas[category]
            if capacity is None:
                raise Problem(
                    "quota_unavailable",
                    f"Cannot confirm capacity for {category}. Check permissions and try later.",
                    account=account,
                )
            if capacity["remaining"] < required:
                raise Problem(
                    "quota_exhausted",
                    f"Wait for the {category} quota to reset.",
                    account=account,
                    retryable=True,
                    remaining=capacity["remaining"],
                )
        published: list[Result] = []
        deadline = asyncio.get_running_loop().time() + settings.media.tunnel_timeout
        async with delivery(settings, local_sources(posts)) as delivered:
            for post in posts:
                try:
                    result = await publish(api, post, delivered, deadline, parent)
                    published.append(result)
                    parent = result["id"]
                    await permalink(api, result, more_posts=len(published) < len(posts))
                except Problem as exc:
                    exc.details.update(
                        published=published, failed_index=len(published), reply_to=parent
                    )
                    raise
        return {"published": published}

    @server.tool(annotations=WRITE)
    async def reply_to_post(
        account: str,
        post: str,
        text: str | None = None,
        media: list[Media] | None = None,
        topic_tag: str | None = None,
        reply_control: ReplyControl | None = None,
        enable_reply_approvals: bool | None = None,
        app: str | None = None,
    ) -> Result:
        """Reply to a post using its ID or Threads permalink."""
        return await single(
            account,
            app,
            text,
            media,
            topic_tag,
            reply_control,
            enable_reply_approvals,
            reply_to=post,
        )

    @server.tool(annotations=WRITE)
    async def quote_post(
        account: str,
        post: str,
        text: str | None = None,
        media: list[Media] | None = None,
        topic_tag: str | None = None,
        reply_control: ReplyControl | None = None,
        enable_reply_approvals: bool | None = None,
        app: str | None = None,
    ) -> Result:
        """Publish a quote of a post using its ID or Threads permalink."""
        return await single(
            account, app, text, media, topic_tag, reply_control, enable_reply_approvals, quote=post
        )

    @server.tool(annotations=WRITE)
    async def repost(account: str, post: str, app: str | None = None) -> Result:
        """Reshare one post by ID or Threads permalink without adding commentary."""
        api = await client(account, app)
        target = await post_id(api, post)
        result = await api.post(f"{target}/repost")
        if not result.get("id"):
            raise Problem("unknown", "Check recent reposts before retrying.", account=account)
        return {"id": result["id"]}
