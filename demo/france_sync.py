"""Synchronize explicit, dated reports from the French visa discussion."""
import asyncio
from datetime import datetime, date, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
PATH = ROOT / "runtime/france-feed.json"
MOSCOW = timezone(timedelta(hours=3))
START = datetime(2026, 12, 13, tzinfo=MOSCOW)
DATE = r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?!\d)"
LABEL = r"(подача|подал[аи]?|одобрили|отказ|паспорт готов|одобрение)"
EVENT = re.compile(rf"\b{LABEL}\b[ :–—-]*{DATE}|(?<!\d){DATE}[ :–—-]*\b{LABEL}\b")

def parse_report(mid, timestamp, text):
    day = timestamp.astimezone(MOSCOW).date()
    text = text.lower().replace("ё", "е")
    if timestamp < START or re.search(r"\?|итал|испан|отказа нет|не одобр|не отказ|не подал", text):
        return None
    events = []
    for match in EVENT.finditer(text):
        label, d, m, y, d2, m2, y2, label2 = match.groups()
        label = label or label2
        year = y or y2
        try:
            when = date(2000 + int(year) % 100 if year else day.year, int(m or m2), int(d or d2))
            if not year and when > day:
                when = when.replace(year=day.year-1)
        except ValueError:
            return None
        if not 0 <= (day-when).days <= 180:
            return None
        kind = ("submitted" if label.startswith("пода") else "approved" if label.startswith("одобр")
                else "refused" if label == "отказ" else "passport_ready")
        events.append(dict(type=kind, date=when.isoformat()))
    if len(events) != 2 or events[0]["type"] != "submitted" or events[1]["type"] == "submitted":
        return None
    if events[0]["date"] > events[1]["date"]:
        return None
    city = None
    if re.search(r"\b(?:москв[ае]|мск)\b", text):
        city = "Москва"
    if re.search(r"петербург|\bспб\b|\bпитер", text):
        city = None if city else "Санкт-Петербург"
    result = events[1]["type"]
    return dict(case_id=f"TG-{mid}", filing_city=city, events=events,
                outcome=result if result != "passport_ready" else None,
                last_reported_at=day.isoformat(), destination_country="France")

def publish(snapshot):
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False))
    tmp.replace(PATH)


def import_file(path):
    export = json.loads(path.read_text(encoding="utf-8-sig"))
    group = export["id"]
    title = export["name"].lower()
    if not isinstance(group, int) or not ("виза во францию" in title and "@vfs_france" in title):
        raise ValueError("Unexpected group")
    previous = json.loads(PATH.read_text()) if PATH.exists() else {}
    if previous.get("group", group) != group:
        raise ValueError("Different group")
    cards = {card["case_id"]: card for card in previous.get("cards", [])}
    original = cards.copy()
    count = 0
    for msg in export["messages"]:
        if msg["type"] != "message" or "forwarded_from" in msg:
            continue
        stamp = datetime.fromtimestamp(int(msg["date_unixtime"]), MOSCOW)
        if stamp < START:
            continue
        count += 1
        text = msg.get("text", "")
        if isinstance(text, list):
            text = "".join(t if isinstance(t, str) else t["text"] for t in text)
        mid = int(msg["id"])
        card = parse_report(mid, stamp, text)
        if card:
            cards[card["case_id"]] = card
        else:
            cards.pop(f"TG-{mid}", None)
    if cards != original:
        snapshot = dict(previous, group=group, checked=datetime.now(MOSCOW).isoformat(),
                        cards=sorted(cards.values(), key=lambda c: c["last_reported_at"], reverse=True))
        publish(snapshot)
    added = len(cards.keys() - original.keys())
    changed = sum(cards.get(k) != v for k, v in original.items())
    print(f"Сообщений с 13.12.2026 — {count}. Добавлено историй — {added}. Изменено или исключено — {changed}.")


async def update(client):
    group = await client.get_entity("visa_france_chat")
    if not getattr(group, "megagroup", False):
        raise ValueError("Expected a discussion group")
    previous = json.loads(PATH.read_text()) if PATH.exists() else {}
    if previous.get("group", group.id) != group.id:
        raise ValueError("Group changed")
    # Re-read the last two days for edits and deletions. Publish only complete snapshots.
    since = max(START, datetime.fromisoformat(previous["api_checked"])-timedelta(days=2)) if "api_checked" in previous else START
    cards = [c for c in previous.get("cards", []) if c["last_reported_at"] < since.date().isoformat()]
    cutoff = since.replace(hour=0, minute=0, second=0, microsecond=0)
    checked = datetime.now(MOSCOW)
    async for msg in client.iter_messages(group):
        if msg.date < cutoff:
            break
        if not msg.fwd_from:
            card = parse_report(msg.id, msg.date, msg.raw_text or "")
            if card:
                cards.append(card)
    snapshot = dict(checked=checked.isoformat(), api_checked=checked.isoformat(), group=group.id, cards=cards)
    publish(snapshot)
    print("Telegram ·", checked.isoformat(), "историй с двумя датами:", len(cards), flush=True)

async def main():
    from telethon import TelegramClient
    from telethon.errors import FloodWaitError
    from getpass import getpass
    config = ROOT / "runtime/telegram.local"
    if config.exists():
        key, secret = json.loads(config.read_text())
    else:
        key = int(os.getenv("TELEGRAM_API_ID") or input("App api_id: "))
        secret = os.getenv("TELEGRAM_API_HASH") or getpass("App api_hash: ")
        if not re.fullmatch(r"[a-fA-F0-9]{32}", secret):
            raise ValueError("Проверьте api_hash")
        config.write_text(json.dumps([key, secret]))
    client = TelegramClient(str(ROOT / "runtime/france.session"), key, secret, receive_updates=False)
    await client.start()
    try:
        while True:
            delay = 3600
            try:
                await update(client)
            except FloodWaitError as error:
                delay = max(60, error.seconds+1)
            except (OSError, asyncio.TimeoutError) as error:
                print(type(error).__name__, "Повтор через 5 минут")
                delay = 300
            if "--once" in sys.argv:
                break
            await asyncio.sleep(delay)
    finally:
        await client.disconnect()

if __name__ == "__main__":
    os.umask(0o077)
    with (ROOT / "runtime/sync.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if sys.argv[1:2] == ["--import"]:
            import_file(Path(sys.argv[2]))
        else:
            asyncio.run(main())
