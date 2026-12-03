-- Migration 002 — Telegram approval state (Phase 6).
-- Applied in order; version tracked in schema_migrations.
-- All state lives in the DB (never on disk) so polling offset and
-- processed callbacks survive the ephemeral VM and a GitHub Actions run.

CREATE TABLE IF NOT EXISTS telegram_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processed_callbacks (
    callback_query_id TEXT PRIMARY KEY,
    update_id INTEGER UNIQUE,
    decision_id TEXT,
    action TEXT,
    reviewer_id TEXT,
    result TEXT NOT NULL,
    processed_at TEXT NOT NULL
);

-- The review message that carries the inline keyboard. Added here so the
-- approval row keeps its binding (video/sha/versions) and its message.
ALTER TABLE approvals ADD COLUMN telegram_message_id TEXT;
