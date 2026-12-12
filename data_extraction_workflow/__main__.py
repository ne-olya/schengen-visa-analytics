"""Import Telegram Desktop exports and inspect their reply context."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import sys

from .telegram.reply_context import build_window
from .telegram.desktop_export import ChatExport, load_export


def export_stats(export: ChatExport) -> dict:
    ids = {message.message_id for message in export.messages}
    parents = [
        message.reply_to_message_id
        for message in export.messages
        if message.reply_to_message_id is not None
    ]
    resolved = sum(parent in ids for parent in parents)
    return {
        "chat_id": export.source.chat_id,
        "username": export.source.username,
        "messages": len(export.messages),
        "resolved_replies": resolved,
        "missing_parents": len(parents) - resolved,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="Create the workflow tables")
    load = commands.add_parser("import-json", help="Read one Telegram Desktop result.json")
    load.add_argument("path", type=Path)
    load.add_argument("--username", help="Public username, e.g. @example_chat")
    load.add_argument("--dry-run", action="store_true", help="Validate locally without a database")
    commands.add_parser("stats", help="Count stored messages and reply links per chat")
    extract = commands.add_parser("extract", help="Extract cases through Qwen and measure Jev in shadow mode")
    extract.add_argument("--run-id", required=True, help="Reuse a run ID to resume")
    extract.add_argument("--budget-usd", type=Decimal, default=Decimal("1"))
    extract.add_argument("--workers", type=int, default=10, help="Maximum concurrent batches per stage")
    extract.add_argument("--qwen-only", action="store_true", help="Extract cases without shadow Jev calls")
    report = commands.add_parser("extract-report", help="Read case and model statistics from PostgreSQL")
    report.add_argument("--run-id", required=True)
    report.add_argument("--gold", type=Path, help="Labelled evaluation windows (JSONL)")
    context = commands.add_parser("context", help="Build a reply window around one stored message")
    context.add_argument("--chat", required=True, help="Chat username or numeric ID")
    context.add_argument("--message-id", type=int, required=True)
    context.add_argument("--show-text", action="store_true", help="Include source text in the local output")
    return parser.parse_args()


def run_database(args: argparse.Namespace, export: ChatExport | None) -> dict | list:
    from psycopg import Error

    from .db import postgres

    try:
        with postgres.open_database() as connection:
            if args.command == "init-db":
                postgres.initialize(connection)
                return {"initialized": True}
            if export is not None:
                return {
                    **export_stats(export),
                    "messages_written": postgres.store_export(connection, export),
                }
            if args.command == "stats":
                return postgres.source_stats(connection)
            if args.command == "extract":
                from .pipeline.run import run
                return run(connection, run_id=args.run_id, budget=args.budget_usd, workers=args.workers, qwen_only=args.qwen_only)
            if args.command == "extract-report":
                from .pipeline.report import report
                return report(connection, run_id=args.run_id, gold=args.gold)

            chat_id = postgres.resolve_chat(connection, args.chat)
            chain = postgres.load_reply_chain(connection, chat_id, args.message_id)
            if not chain:
                raise ValueError(f"Message {args.message_id} is absent from chat {chat_id}")
            window = build_window(chain)
            if not args.show_text:
                for message in window["messages"]:
                    del message["text"]
            return {"chat_id": chat_id, **window}
    except Error as exc:
        raise ValueError(str(exc).strip()) from exc


def main() -> int:
    args = parse_args()
    try:
        export = None
        if args.command == "import-json":
            export = load_export(args.path, username=args.username)
            if args.dry_run:
                print(json.dumps(export_stats(export), ensure_ascii=False, indent=2))
                return 0
        print(json.dumps(run_database(args, export), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
