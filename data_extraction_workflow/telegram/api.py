"""Read authorized supergroup history through a local Telegram user session."""

import asyncio
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
import tomllib
from zoneinfo import ZoneInfo

from .desktop_export import ChatExport, ChatSource, Message, _author


def settings():
    key = os.environ.get("TELEGRAM_API_ID", "")
    secret = os.environ.get("TELEGRAM_API_HASH", "").strip()
    if not key.isdecimal() or not secret:
        raise ValueError("Set TELEGRAM_API_ID and TELEGRAM_API_HASH in .env")
    session = Path(os.environ.get("TELEGRAM_SESSION", ".telegram-workflow.session")).expanduser()
    return session, int(key), secret


def client():
    try:
        from telethon import TelegramClient
    except ImportError as exc:
        raise ValueError("Install the telegram extra with uv sync --extra telegram") from exc
    session, key, secret = settings()
    # The session grants account access. Restrict the permissions of newly created files.
    previous = os.umask(0o077)
    try:
        return TelegramClient(str(session), key, secret, receive_updates=False)
    finally:
        os.umask(previous)


def login():
    async def authorize():
        async with client():
            return {"session": str(settings()[0]), "authorized": True}
    return asyncio.run(authorize())


def normalize(message, chat_id, timezone):
    from telethon import types
    peer = message.from_id
    author = None
    if isinstance(peer, types.PeerUser):
        author = f"user{peer.user_id}"
    elif isinstance(peer, types.PeerChannel):
        author = f"channel{peer.channel_id}"
    elif isinstance(peer, types.PeerChat):
        author = f"chat{peer.chat_id}"
    author_key, author_kind = _author(chat_id, author)
    text = getattr(message, "raw_text", None) or ""
    media = getattr(message, "media", None)
    if isinstance(message, types.MessageService):
        kind = "service"
    elif isinstance(media, types.MessageMediaPhoto):
        kind = "photo"
    elif media:
        kind = "rich_message"
    else:
        kind = "text" if text.strip() else "empty"
    offset = int(message.date.astimezone(timezone).utcoffset().total_seconds() // 60)
    reply = getattr(message, "reply_to", None)
    parent = message.reply_to_msg_id if not getattr(reply, "reply_to_peer_id", None) else None
    return Message(message.id, author_key, author_kind, message.date,
                   getattr(message, "edit_date", None), text, kind, parent, offset)


def collect(connection, config):
    from ..db.postgres import store_export

    with config.open("rb") as file:
        spec = tomllib.load(file).get("telegram", {})
    days = spec.get("initial_days", 30)
    chats = spec.get("chats", [])
    if type(days) is not int or not 1 <= days <= 365:
        raise ValueError("telegram.initial_days must be an integer from 1 to 365")
    if not isinstance(chats, list) or not chats or any(not isinstance(x, str) or not x.strip() for x in chats):
        raise ValueError("telegram.chats must list the target group usernames")
    timezone = ZoneInfo(spec.get("timezone", "UTC"))
    cutoff = datetime.now(UTC) - timedelta(days=days)

    async def fetch():
        from telethon import types
        telegram = client()
        summary = []
        await telegram.connect()
        try:
            if not await telegram.is_user_authorized():
                raise ValueError("Run telegram-login once to authorize the local user session")
            for selector in dict.fromkeys(chats):
                entity = await telegram.get_entity(selector)
                if not isinstance(entity, types.Channel) or not entity.megagroup:
                    raise ValueError(f"{selector} must be an accessible Telegram supergroup")
                stored = connection.execute("""
                    SELECT enabled, GREATEST(last_collected_message_id, (
                        SELECT max(message_id) FROM messages WHERE chat_id = %s
                    ))
                    FROM telegram_sources WHERE chat_id = %s
                """, (entity.id, entity.id)).fetchone()
                connection.commit()
                if stored and not stored[0]:
                    continue
                cursor = stored[1] if stored else None
                messages = []
                async for message in telegram.iter_messages(entity, min_id=cursor or 0):
                    if cursor is None and message.date < cutoff:
                        break
                    messages.append(normalize(message, entity.id, timezone))
                source = ChatSource(entity.id, "public_supergroup" if entity.username else "private_supergroup",
                                    entity.title, entity.username)
                with connection.transaction():
                    written = store_export(connection, ChatExport(source, messages))
                summary.append({"chat_id": entity.id, "username": entity.username,
                                "downloaded": len(messages), "messages_written": written})
        finally:
            await telegram.disconnect()
        return summary

    try:
        from telethon.errors import RPCError
    except ImportError as exc:
        raise ValueError("Install the telegram extra with uv sync --extra telegram") from exc
    try:
        return asyncio.run(fetch())
    except RPCError as exc:
        raise ValueError(f"Telegram collection failed: {exc}") from exc
