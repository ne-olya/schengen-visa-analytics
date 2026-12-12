CREATE TABLE IF NOT EXISTS telegram_sources (
    chat_id bigint PRIMARY KEY,
    chat_type text NOT NULL,
    title text NOT NULL,
    username text,
    enabled boolean NOT NULL DEFAULT true,
    last_collected_message_id bigint,
    last_collected_at timestamptz
);

CREATE TABLE IF NOT EXISTS messages (
    chat_id bigint NOT NULL REFERENCES telegram_sources(chat_id),
    message_id bigint NOT NULL,
    author_key text,
    author_kind text,
    published_at timestamptz NOT NULL,
    local_utc_offset_minutes smallint CHECK (local_utc_offset_minutes BETWEEN -1439 AND 1439),
    edited_at timestamptz,
    text text NOT NULL,
    content_kind text NOT NULL,
    reply_to_message_id bigint,
    processing_status text NOT NULL DEFAULT 'pending'
        CHECK (processing_status IN ('pending', 'done', 'needs_context', 'failed')),
    processed_at timestamptz,
    queued_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (chat_id, message_id)
);

-- An export can omit the parent, so the reply ID deliberately has no foreign key.
CREATE INDEX IF NOT EXISTS messages_reply_idx
    ON messages (chat_id, reply_to_message_id)
    WHERE reply_to_message_id IS NOT NULL;

-- Prior installations have completed ledger rows and no queue timestamp yet.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS queued_at timestamptz NOT NULL DEFAULT '1970-01-01 00:00:00+00';
ALTER TABLE messages ALTER COLUMN queued_at SET DEFAULT now();
