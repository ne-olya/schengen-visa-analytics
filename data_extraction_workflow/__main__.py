"""Import Telegram Desktop exports and inspect their reply context."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import sys

from .pipeline.contracts import EVENT_TYPES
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
        "unsupported_records": export.unsupported_count,
        "resolved_replies": resolved,
        "missing_parents": len(parents) - resolved,
    }


def extraction_options(parser):
    parser.add_argument("--run-id", default="incremental", help="Ledger label; use the same ID to resume")
    parser.add_argument("--budget-usd", type=Decimal, default=Decimal("1"))
    parser.add_argument("--workers", type=int, default=10, help="Maximum concurrent batches per stage")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--jev-shadow", action="store_true", help="Also measure Jev without skipping Qwen")
    modes.add_argument("--qwen-only", action="store_true", help="Use Qwen only (default)")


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
    extraction_options(extract)
    workflow = commands.add_parser("run", help="Import Desktop JSON or configured Telegram history, then extract")
    inputs = workflow.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--export", nargs=2, action="append", metavar=("USERNAME", "RESULT_JSON"))
    inputs.add_argument("--config", type=Path)
    extraction_options(workflow)
    commands.add_parser("telegram-login", help="Authorize a local Telegram user session once")
    for command in ("search", "ask"):
        query = commands.add_parser(command, help="Search case cards" if command == "search" else "Answer using cases")
        query.add_argument("question")
        query.add_argument("--country", help="Destination country as stored in the cards")
        query.add_argument("--city", help="Filing city")
        query.add_argument("--event", choices=EVENT_TYPES)
        query.add_argument("--limit", type=int, default=5)
        if command == "ask":
            query.add_argument("--budget-usd", type=Decimal, default=Decimal("0.01"))
    benchmark = commands.add_parser("eval-rag", help="Measure case retrieval and optionally generation")
    benchmark.add_argument("--labels", required=True, type=Path)
    benchmark.add_argument("--generate", action="store_true")
    report = commands.add_parser("extract-report", help="Read case and model statistics from PostgreSQL")
    report.add_argument("--run-id", required=True)
    report.add_argument("--gold", type=Path, help="Labelled evaluation windows (JSONL)")
    cases_eval = commands.add_parser("eval-cases", help="Score a Qwen run on reviewed fields and case links")
    cases_eval.add_argument("--run-id", required=True)
    cases_eval.add_argument("--gold", required=True, type=Path)
    cases_eval.add_argument("--pairs", type=Path)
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
            if args.command in ("run", "extract"):
                from .pipeline.run import run

                imported = None
                if args.command == "run":
                    postgres.initialize(connection)
                    connection.commit()
                    if args.config:
                        from .telegram.api import collect

                        imported = collect(connection, args.config)
                    else:
                        exports = [load_export(Path(path), username) for username, path in args.export]
                        with connection.transaction():
                            imported = [
                                {**export_stats(item), "messages_written": postgres.store_export(connection, item)}
                                for item in exports
                            ]
                result = run(connection, run_id=args.run_id, budget=args.budget_usd, workers=args.workers,
                             qwen_only=not args.jev_shadow)
                if imported is not None:
                    result["imports"] = imported
                return result
            if args.command in ("search", "ask"):
                from .pipeline import rag

                cards = rag.search(connection, args.question, country=args.country, city=args.city,
                                   event=args.event, limit=args.limit)
                if args.command == "search":
                    return {"count": len(cards), "cards": cards}
                return rag.answer(args.question, cards, budget=args.budget_usd)
            if args.command == "eval-rag":
                from .evaluation.rag_eval import benchmark

                return benchmark(connection, args.labels, generate=args.generate)
            if args.command == "eval-cases":
                from .evaluation.case_eval import evaluate_run

                return evaluate_run(connection, args.run_id, args.gold, args.pairs)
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
        if args.command == "telegram-login":
            from .telegram.api import login

            result = login()
        else:
            result = run_database(args, export)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command in ("run", "extract") and result["status"] != "complete":
            return 1
        if args.command == "ask" and result["status"] == "model_error":
            return 1
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
