"""Console entry point."""

import argparse
import asyncio
import json
import logging
import sys

from threads_mcp.config import Settings
from threads_mcp.errors import Problem
from threads_mcp.log import configure_logging


async def dispatch(args: list[str]) -> int:
    if args and args[0] != "auth":
        parser = argparse.ArgumentParser(
            prog="threads-mcp",
            description="Serve Threads over stdio. Run threads-mcp auth --help to manage accounts.",
        )
        if args[0] in ("-h", "--help"):
            parser.print_help()
            return 0
        parser.error("Use threads-mcp auth --help to manage accounts.")

    settings = Settings.load()
    configure_logging(level=settings.logging.level)
    if args:
        from threads_mcp.cli import run

        return await run(settings, args)

    from threads_mcp.auth import Accounts
    from threads_mcp.server import create_server

    accounts = Accounts(settings)
    server = create_server(settings, accounts)
    await accounts.verify()

    async def renew() -> None:
        while True:
            await asyncio.sleep(24 * 60 * 60)
            try:
                await accounts.verify()
            except Problem:
                logging.getLogger(__name__).warning("Periodic credential check failed")

    async with asyncio.TaskGroup() as tasks:
        renewal = tasks.create_task(renew())
        try:
            await server.run_stdio_async()
        finally:
            renewal.cancel()
    return 0


def main() -> None:
    try:
        status = asyncio.run(dispatch(sys.argv[1:]))
    except KeyboardInterrupt:
        status = 130
    except Exception as exc:
        message = (
            exc.message
            if isinstance(exc, Problem)
            else "Unexpected error. Check your local installation and configuration."
        )
        print(json.dumps({"level": "ERROR", "message": message}), file=sys.stderr)
        status = 1
    raise SystemExit(status)
