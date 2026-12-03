-- Migration 001 — initial schema (portable SQL, SQLite first).
-- Applied in order; version tracked in schema_migrations.
-- Foreign keys are enforced by the application (PRAGMA foreign_keys=ON).

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS niches (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    language TEXT NOT NULL,
    dialect TEXT NOT NULL,
    tone TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    template_set TEXT NOT NULL,
    approval_required INTEGER NOT NULL DEFAULT 1,
    requires_human_review INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    niche_id INTEGER NOT NULL REFERENCES niches(id),
    platform TEXT NOT NULL,
    handle_placeholder TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ideas (
    id INTEGER PRIMARY KEY,
    niche_id INTEGER NOT NULL REFERENCES niches(id),
    topic TEXT NOT NULL,
    topic_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS topics_used (
    topic_hash TEXT PRIMARY KEY,
    video_id INTEGER REFERENCES videos(id),
    used_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    video_id INTEGER REFERENCES videos(id),
    kind TEXT NOT NULL,
    url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    data_date TEXT,
    reference_text TEXT,
    licence TEXT
);

CREATE TABLE IF NOT EXISTS scripts (
    id INTEGER PRIMARY KEY,
    video_id INTEGER NOT NULL REFERENCES videos(id),
    version INTEGER NOT NULL,
    text TEXT NOT NULL,
    model TEXT,
    verification_status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (video_id, version)
);

CREATE TABLE IF NOT EXISTS captions (
    id INTEGER PRIMARY KEY,
    video_id INTEGER NOT NULL REFERENCES videos(id),
    version INTEGER NOT NULL,
    text TEXT NOT NULL,
    hashtags TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (video_id, version)
);

CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY,
    video_id INTEGER REFERENCES videos(id),
    kind TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_url TEXT,
    licence TEXT,
    attribution TEXT,
    local_path TEXT,
    sha256 TEXT
);

CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY,
    niche_id INTEGER NOT NULL REFERENCES niches(id),
    account_id INTEGER REFERENCES accounts(id),
    title TEXT NOT NULL,
    file_path TEXT,
    sha256 TEXT UNIQUE,
    duration_s REAL,
    width INTEGER,
    height INTEGER,
    template TEXT,
    voice TEXT,
    music_asset_id INTEGER REFERENCES assets(id),
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY,
    video_id INTEGER NOT NULL UNIQUE REFERENCES videos(id),
    decision_id TEXT NOT NULL UNIQUE,
    callback_nonce TEXT NOT NULL UNIQUE,
    script_version INTEGER NOT NULL,
    caption_version INTEGER NOT NULL,
    video_sha256 TEXT NOT NULL,
    status TEXT NOT NULL,
    decided_by TEXT,
    decided_at TEXT,
    note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS publish_log (
    id INTEGER PRIMARY KEY,
    video_id INTEGER NOT NULL REFERENCES videos(id),
    decision_id TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL,
    instagram_media_id TEXT,
    container_id TEXT,
    public_url TEXT,
    status TEXT NOT NULL,
    published_at TEXT,
    error_json TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    job_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    state TEXT NOT NULL,
    payload_json TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT PRIMARY KEY,
    request_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    response_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS errors (
    id INTEGER PRIMARY KEY,
    job_id INTEGER REFERENCES jobs(id),
    stage TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analytics (
    id INTEGER PRIMARY KEY,
    video_id INTEGER REFERENCES videos(id),
    platform TEXT NOT NULL,
    metric TEXT NOT NULL,
    value REAL NOT NULL,
    measured_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quota_usage (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    metric TEXT NOT NULL,
    used INTEGER NOT NULL,
    limit_hint INTEGER,
    measured_at TEXT NOT NULL
);
