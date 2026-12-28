"""Private account administration over the local console."""

import argparse
import getpass
import json
import sys
import warnings
from typing import Never

from threads_mcp.auth import Accounts
from threads_mcp.config import Settings
from threads_mcp.errors import Problem


class PrivateParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        self.exit(
            2,
            "Invalid arguments. Run threads-mcp auth --help. Enter credentials at the hidden prompt.\n",
        )


def hidden(prompt: str) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt).strip()


async def run(settings: Settings, args: list[str]) -> int:
    parser = PrivateParser(prog="threads-mcp auth", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    commands.add_parser("list")
    commands.add_parser("doctor")
    commands.add_parser("add").add_argument("--app")
    for name in ("remove", "refresh"):
        action = commands.add_parser(name)
        action.add_argument("account")
        action.add_argument("--app")
    options = parser.parse_args(args[1:])
    accounts = Accounts(settings)
    try:
        if options.command == "setup":
            await accounts.setup(input("Threads App ID: ").strip(), hidden("Threads App Secret: "))
            print("Registered Threads app.")
        elif options.command == "doctor":
            print(json.dumps(await accounts.verify()))
        elif options.command == "list":
            print(json.dumps([c.model_dump() for c in await accounts.connections()]))
        elif options.command == "add":
            apps = await accounts.apps()
            if not apps:
                raise Problem("invalid_app", "Run auth setup first.")
            app = options.app or (
                apps[0] if len(apps) == 1 else input(f"Choose App ID ({', '.join(apps)}): ").strip()
            )
            connection = await accounts.add(app, hidden("Long-lived token: "))
            print(f"Connected {connection.account}.")
        elif options.command == "refresh":
            await accounts.refresh(options.account, options.app)
            print("Token refreshed.")
        elif options.command == "remove":
            await accounts.remove(options.account, options.app)
            print("Removed connection.")
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print("Input cancelled. Run the command in a private terminal.", file=sys.stderr)
        return 1
    except Problem as exc:
        print(exc.message, file=sys.stderr)
        return 1
    return 0
