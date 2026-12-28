"""Normalize a single-supergroup export made by Telegram Desktop."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

SUPERGROUP_TYPES = {"private_supergroup", "public_supergroup"}


class ExportError(ValueError):
    """The file is outside the supported Telegram Desktop export format."""


@dataclass(frozen=True)
class ChatSource:
    chat_id: int
    chat_type: str
    title: str
    username: str | None


@dataclass(frozen=True)
class Message:
    message_id: int
    author_key: str | None
    author_kind: str | None
    published_at: datetime
    edited_at: datetime | None
    text: str
    content_kind: str
    reply_to_message_id: int | None
    local_utc_offset_minutes: int | None = None


@dataclass(frozen=True)
class ChatExport:
    source: ChatSource
    messages: list[Message]
    unsupported_count: int = 0


def _positive_id(value: object, field: str) -> int:
    if type(value) is not int or not 0 < value < 2**63:
        raise ExportError(f"{field}: expected a positive 64-bit integer")
    return value


def _timestamp(value: object, field: str) -> datetime:
    if type(value) is not int and (
        not isinstance(value, str) or re.fullmatch(r"-?[0-9]+", value) is None
    ):
        raise ExportError(f"{field}: expected Unix seconds")
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (OverflowError, OSError, ValueError) as exc:
        raise ExportError(f"{field}: invalid Unix timestamp") from exc


def _local_utc_offset(value: object, published_at: datetime) -> int | None:
    if not isinstance(value, str):
        return None
    try:
        displayed_at = datetime.fromisoformat(value)
    except ValueError:
        return None
    if displayed_at.tzinfo is None:
        offset = displayed_at.replace(tzinfo=UTC) - published_at
    else:
        if displayed_at.astimezone(UTC) != published_at:
            return None
        offset = displayed_at.utcoffset()
    seconds = offset.total_seconds()
    if abs(seconds) < 86400 and seconds % 60 == 0:
        return int(seconds // 60)
    return None


def _message_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        raise ExportError("text: expected a string or a list of fragments")

    fragments = []
    for fragment in value:
        if isinstance(fragment, dict):
            fragment = fragment.get("text")
        if not isinstance(fragment, str):
            raise ExportError("text: expected each fragment to contain a string")
        fragments.append(fragment)
    return "".join(fragments)


def _content_kind(message: dict, plain_text: str) -> str:
    if message.get("type") == "service":
        return "service"
    if "rich_message" in message:
        return "rich_message"
    if "photo" in message:
        return "photo"
    media_type = message.get("media_type")
    if isinstance(media_type, str) and media_type:
        return media_type
    if "file" in message:
        return "file"
    return "text" if plain_text.strip() else "empty"


def _author(chat_id: int, from_id: object) -> tuple[str | None, str | None]:
    if from_id is None:
        return None, None
    if not isinstance(from_id, str) or not from_id:
        raise ExportError("from_id: expected a non-empty string")

    match = re.fullmatch(r"(user|channel|chat)[0-9]+", from_id)
    author_kind = match.group(1) if match else "unknown"
    payload = f"{chat_id}:{from_id}".encode("utf-8")
    # This identifier is scoped to the chat. It is a pseudonym, not anonymization.
    return hashlib.sha256(payload).hexdigest(), author_kind


def _load_message(message: dict, message_id: int, chat_id: int) -> Message:
    author_key, author_kind = _author(chat_id, message.get("from_id"))
    text = _message_text(message.get("text"))
    edited = message.get("edited_unixtime")
    reply = message.get("reply_to_message_id")
    published_at = _timestamp(message.get("date_unixtime"), "date_unixtime")
    return Message(
        message_id=message_id,
        author_key=author_key,
        author_kind=author_kind,
        published_at=published_at,
        edited_at=None if edited is None else _timestamp(edited, "edited_unixtime"),
        text=text,
        content_kind=_content_kind(message, text),
        reply_to_message_id=None if reply is None else _positive_id(reply, "reply_to_message_id"),
        local_utc_offset_minutes=_local_utc_offset(message.get("date"), published_at),
    )


def load_export(path: Path, username: str | None = None) -> ChatExport:
    """Read and validate a single chat before handing any messages to storage."""
    try:
        with path.open(encoding="utf-8-sig") as file:
            raw = json.load(file)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ExportError(f"{path.name}: expected a UTF-8 JSON export") from exc

    if not isinstance(raw, dict) or not isinstance(raw.get("messages"), list):
        raise ExportError(f"{path.name}: expected a single chat export with a messages array")
    chat_id = _positive_id(raw.get("id"), "chat id")
    chat_type = raw.get("type")
    if not isinstance(chat_type, str) or chat_type not in SUPERGROUP_TYPES:
        raise ExportError(f"{path.name}: expected a public or private supergroup export")
    title = raw.get("name")
    if not isinstance(title, str):
        raise ExportError("chat name: expected a string")
    if username is not None:
        username = username.strip().removeprefix("@")
        if re.fullmatch(r"[A-Za-z0-9_]+", username) is None:
            raise ExportError("username: expected a Telegram handle, without a URL")

    messages = []
    seen_ids = set()
    unsupported_count = 0
    for row, message in enumerate(raw["messages"], start=1):
        if not isinstance(message, dict):
            raise ExportError(f"message at row {row}: expected an object")
        message_id = _positive_id(message.get("id"), f"message id at row {row}")
        if message_id in seen_ids:
            raise ExportError(f"duplicate message id {message_id}")
        seen_ids.add(message_id)

        # Telegram Desktop emits ID-only placeholders for unavailable messages.
        # They have no text, timestamp or reply metadata to import.
        if message.get("type") == "unsupported" and set(message) == {"id", "type"}:
            unsupported_count += 1
            continue

        try:
            messages.append(_load_message(message, message_id, chat_id))
        except ExportError as exc:
            raise ExportError(f"message {message_id}: {exc}") from exc

    return ChatExport(ChatSource(chat_id, chat_type, title, username), messages, unsupported_count)
