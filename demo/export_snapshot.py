"""Export only anonymous French cards from the team's processed pg_dump archive."""
import argparse
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parent


def export(archive, pg_restore):
    sql = subprocess.check_output([pg_restore, "--data-only", "--no-owner", "--file=-", str(archive)], text=True)
    tables = {}
    table = None
    for line in sql.splitlines():
        match = re.fullmatch(r"COPY public\.(\w+) \((.+)\) FROM stdin;", line)
        if match:
            table, columns = match[1], match[2].split(", ")
            tables[table] = []
        elif line == r"\.":
            table = None
        elif table:
            values = [None if v == r"\N" else re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n", "r": "\r"}.get(m[1], m[1]), v)
                      for v in line.split("\t")]
            tables[table].append(dict(zip(columns, values, strict=True)))
    messages = {(r["chat_id"], r["message_id"]): r["published_at"] for r in tables["messages"]}
    sources = {r["chat_id"]: r["username"] for r in tables["telegram_sources"]}
    cards = {}
    for c in tables["cases"]:
        if c["destination_country"] not in ("France", "Франция"):
            continue
        # Explicit allowlist: no names, author keys, quotes or message bodies.
        cards[c["case_id"]] = {k: c[k] for k in ("case_id", "destination_country", "filing_city", "status", "outcome")}
        cards[c["case_id"]]["destination_country"] = "France"
        cards[c["case_id"]].update(events=[], last_reported_at="")
    for e in tables["case_events"]:
        if e["case_id"] not in cards:
            continue
        card = cards[e["case_id"]]
        reported = messages[(e["source_chat_id"], e["source_message_id"])]
        event = dict(type=e["event_type"], date=e["occurred_on"], reported_at=reported)
        username = sources[e["source_chat_id"]]
        if username and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]+", username):
            event["url"] = f"https://t.me/{username}/{e['source_message_id']}"
        card["events"].append(event)
        card["last_reported_at"] = max(card["last_reported_at"], reported)
    return [c for c in cards.values() if c["events"]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-restore", default="pg_restore")
    parser.add_argument("--archive", type=Path, default=ROOT.parent / "data_extraction_workflow/db/snapshot_december_processed.dump")
    args = parser.parse_args()
    cards = export(args.archive, args.pg_restore)
    target = ROOT / "data/cases-december.jsonl"
    target.parent.mkdir(exist_ok=True)
    target.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cards))
    print(f"Exported {len(cards)} anonymous French cards to {target}")
