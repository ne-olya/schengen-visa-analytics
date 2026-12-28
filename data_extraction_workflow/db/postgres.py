"""PostgreSQL storage for Telegram sources and messages."""

import os
from pathlib import Path

from psycopg import Connection, connect
from psycopg.rows import dict_row

from ..telegram.desktop_export import ChatExport, Message


EXTRACTION_LOCK = 8_641_507_190

UPSERT_SOURCE = """
    INSERT INTO telegram_sources AS stored (chat_id, chat_type, title, username)
    VALUES (%s, %s, %s, %s)
    ON CONFLICT (chat_id) DO UPDATE SET
        chat_type = EXCLUDED.chat_type,
        title = EXCLUDED.title,
        username = COALESCE(EXCLUDED.username, stored.username)
"""

UPSERT_MESSAGE = """
    INSERT INTO messages AS stored (
        chat_id, message_id, author_key, author_kind, published_at, edited_at,
        text, content_kind, reply_to_message_id, local_utc_offset_minutes
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (chat_id, message_id) DO UPDATE SET
        author_key = EXCLUDED.author_key,
        author_kind = EXCLUDED.author_kind,
        published_at = EXCLUDED.published_at,
        edited_at = EXCLUDED.edited_at,
        text = EXCLUDED.text,
        content_kind = EXCLUDED.content_kind,
        reply_to_message_id = EXCLUDED.reply_to_message_id,
        local_utc_offset_minutes = CASE
            WHEN stored.published_at IS DISTINCT FROM EXCLUDED.published_at THEN EXCLUDED.local_utc_offset_minutes
            ELSE COALESCE(stored.local_utc_offset_minutes, EXCLUDED.local_utc_offset_minutes)
        END,
        (processing_status, processed_at, queued_at) = (
            SELECT CASE WHEN needs_processing THEN 'pending' ELSE stored.processing_status END,
                   CASE WHEN needs_processing THEN NULL ELSE stored.processed_at END,
                   CASE WHEN needs_processing THEN now() ELSE stored.queued_at END
            FROM (SELECT ROW(
                stored.author_key, stored.author_kind, stored.published_at, stored.text,
                stored.content_kind, stored.reply_to_message_id
            ) IS DISTINCT FROM ROW(
                EXCLUDED.author_key, EXCLUDED.author_kind, EXCLUDED.published_at, EXCLUDED.text,
                EXCLUDED.content_kind, EXCLUDED.reply_to_message_id
            ) OR (stored.local_utc_offset_minutes IS NULL AND EXCLUDED.local_utc_offset_minutes IS NOT NULL)
            AS needs_processing) AS change
        )
    WHERE COALESCE(EXCLUDED.edited_at, EXCLUDED.published_at)
          >= COALESCE(stored.edited_at, stored.published_at)
      AND (ROW(
          stored.author_key, stored.author_kind, stored.published_at, stored.edited_at,
          stored.text, stored.content_kind, stored.reply_to_message_id
      ) IS DISTINCT FROM ROW(
          EXCLUDED.author_key, EXCLUDED.author_kind, EXCLUDED.published_at, EXCLUDED.edited_at,
          EXCLUDED.text, EXCLUDED.content_kind, EXCLUDED.reply_to_message_id
      ) OR (stored.local_utc_offset_minutes IS NULL AND EXCLUDED.local_utc_offset_minutes IS NOT NULL))
"""

REPLY_CHAIN = """
    WITH RECURSIVE chain AS (
        SELECT m.*, 0 AS depth, ARRAY[m.message_id] AS visited
        FROM messages AS m
        WHERE m.chat_id = %s AND m.message_id = %s

        UNION ALL

        SELECT p.*, chain.depth + 1, chain.visited || p.message_id
        FROM chain
        JOIN messages AS p
          ON p.chat_id = chain.chat_id AND p.message_id = chain.reply_to_message_id
        WHERE NOT (p.message_id = ANY(chain.visited))
    )
    SELECT message_id, author_key, author_kind, published_at, edited_at, text,
           content_kind, reply_to_message_id, local_utc_offset_minutes
    FROM chain
    ORDER BY depth
"""

SOURCE_STATS = """
    SELECT s.chat_id, s.username, COUNT(m.message_id) AS messages,
           COUNT(p.message_id) AS resolved_replies,
           COUNT(m.reply_to_message_id) FILTER (WHERE p.message_id IS NULL) AS missing_parents
    FROM telegram_sources AS s
    LEFT JOIN messages AS m USING (chat_id)
    LEFT JOIN messages AS p
      ON p.chat_id = m.chat_id AND p.message_id = m.reply_to_message_id
    GROUP BY s.chat_id
    ORDER BY s.chat_id
"""


def open_database() -> Connection:
    if dsn := os.environ.get("DATABASE_URL"):
        return connect(dsn, connect_timeout=5)
    if not (password := os.environ.get("POSTGRES_PASSWORD")):
        raise ValueError("Set POSTGRES_PASSWORD in .env or supply DATABASE_URL")
    return connect(
        host="127.0.0.1",
        port=os.environ.get("POSTGRES_PORT", "55432"),
        dbname="visa_workflow",
        user="visa_workflow",
        password=password,
        connect_timeout=5,
    )


def initialize(connection: Connection) -> None:
    schema_dir = Path(__file__).with_name("sql")
    for name in ("01_messages.sql", "02_cases.sql", "03_case_cards.sql"):
        connection.execute((schema_dir / name).read_text(encoding="utf-8"))


def store_export(connection: Connection, export: ChatExport) -> int:
    """Write one export in the caller's transaction and return changed rows."""
    source = export.source
    connection.execute("SELECT pg_advisory_xact_lock(%s)", (EXTRACTION_LOCK,))
    connection.execute(
        UPSERT_SOURCE,
        (source.chat_id, source.chat_type, source.title, source.username),
    )
    with connection.cursor() as cursor:
        cursor.executemany(
            UPSERT_MESSAGE,
            (
                (
                    source.chat_id,
                    message.message_id,
                    message.author_key,
                    message.author_kind,
                    message.published_at,
                    message.edited_at,
                    message.text,
                    message.content_kind,
                    message.reply_to_message_id,
                    message.local_utc_offset_minutes,
                )
                for message in export.messages
            ),
        )
        written = cursor.rowcount
    connection.execute("""
        UPDATE telegram_sources
        SET last_collected_at = now(),
            last_collected_message_id = GREATEST(last_collected_message_id, %s)
        WHERE chat_id = %s
    """, (max((row.message_id for row in export.messages), default=None), source.chat_id))
    return written


def resolve_chat(connection: Connection, selector: str) -> int:
    username = selector.removeprefix("@")
    if username.isdecimal():
        rows = connection.execute(
            "SELECT chat_id FROM telegram_sources WHERE chat_id = %s",
            (int(username),),
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT chat_id FROM telegram_sources WHERE lower(username) = lower(%s)",
            (username,),
        ).fetchall()
    if not rows:
        raise ValueError(f"Chat {selector!r} is absent from the database")
    if len(rows) > 1:
        raise ValueError(f"Chat name {selector!r} is ambiguous; use the numeric chat ID")
    return rows[0][0]


def load_reply_chain(
    connection: Connection, chat_id: int, message_id: int
) -> list[Message]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(REPLY_CHAIN, (chat_id, message_id))
        return [Message(**row) for row in cursor]


def source_stats(connection: Connection) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(SOURCE_STATS)
        return cursor.fetchall()
