"""Command line entry point: `offers-agent <command>`."""

import argparse
import sys

from offers_agent import db
from offers_agent.config import ConfigError, load_settings
from offers_agent.notify.telegram import TelegramClient, TelegramError


def cmd_init_db(args: argparse.Namespace) -> int:
    settings = load_settings()
    db.connect(settings.db_path).close()
    print(f"Database ready: {settings.db_path}")
    return 0


def cmd_check_telegram(args: argparse.Namespace) -> int:
    settings = load_settings()
    settings.require("telegram_bot_token", "telegram_chat_id")
    client = TelegramClient(settings.telegram_bot_token, settings.telegram_chat_id)
    try:
        me = client.get_me()
        client.send_message(
            f"✅ Połączenie działa. Bot: @{me['username']}",
            silent=args.silent,
        )
    finally:
        client.close()
    print(f"Test message sent via @{me['username']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="offers-agent")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="create the SQLite database").set_defaults(func=cmd_init_db)

    tg = sub.add_parser("check-telegram", help="send a test message to the owner")
    tg.add_argument("--silent", action="store_true", help="send without sound")
    tg.set_defaults(func=cmd_check_telegram)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, TelegramError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
