"""Select messages for a model request from a stored Telegram reply chain."""

from datetime import timedelta, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .desktop_export import Message


def build_window(chain: list["Message"], near_ancestors: int = 3) -> dict:
    """Take the focus message followed by its available ancestors, nearest first."""
    if not chain:
        raise ValueError("A reply chain must contain a focus message")

    focus, *ancestors = chain
    oldest = chain[-1]
    selected = {message.message_id for message in chain[:near_ancestors + 1]}
    selected.add(oldest.message_id)

    if focus.author_key is not None:
        earlier_by_author = next(
            (message for message in ancestors if message.author_key == focus.author_key),
            None,
        )
        if earlier_by_author is not None:
            selected.add(earlier_by_author.message_id)

    visible = sorted(
        (message for message in chain if message.message_id in selected),
        key=lambda message: (message.published_at, message.message_id),
    )
    authors: dict[str, str] = {}
    messages = []
    for message in visible:
        author = None
        if message.author_key is not None:
            author = authors.setdefault(message.author_key, f"author_{len(authors) + 1}")
        published_at = message.published_at
        if message.local_utc_offset_minutes is not None:
            offset = timezone(timedelta(minutes=message.local_utc_offset_minutes))
            published_at = published_at.astimezone(offset)
        messages.append(
            {
                "message_id": message.message_id,
                "author": author,
                "author_kind": message.author_kind,
                "published_at": published_at.isoformat(),
                "text": message.text,
                "content_kind": message.content_kind,
                "reply_to_message_id": message.reply_to_message_id,
            }
        )

    known_ids = {message.message_id for message in chain}
    missing_parent_id = oldest.reply_to_message_id
    if missing_parent_id in known_ids:
        missing_parent_id = None

    return {
        "focus_message_id": focus.message_id,
        "available_ancestor_count": len(ancestors),
        "missing_parent_id": missing_parent_id,
        "messages": messages,
    }
