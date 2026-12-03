"""SQLite foundation + Repository layer.

All database access goes through Repository. Core logic never writes raw SQL.
Migrations are plain .sql files, applied in order, tracked in
schema_migrations. Foreign keys are enforced (PRAGMA foreign_keys=ON).
Only portable SQL is used so Turso/Neon can replace SQLite later.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone

MIGRATIONS_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "migrations")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(db_path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn


def apply_migrations(conn: sqlite3.Connection, migrations_dir: str = MIGRATIONS_DIR) -> list[int]:
    """Apply pending migrations in filename order. Returns applied versions."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
    done: list[int] = []
    for name in sorted(os.listdir(migrations_dir)):
        if not name.endswith(".sql"):
            continue
        version = int(name.split("_")[0])
        if version in applied:
            continue
        with open(os.path.join(migrations_dir, name), encoding="utf-8") as fh:
            conn.executescript(fh.read())
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, utcnow()),
        )
        conn.commit()
        done.append(version)
    return done


def table_names(conn: sqlite3.Connection) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
    ]


class Repository:
    """The only place SQL lives. Every method is parameterised."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # -- generic helpers -------------------------------------------------
    def count(self, table: str) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def integrity_check(self) -> str:
        return self.conn.execute("PRAGMA integrity_check").fetchone()[0]

    # -- niches / accounts ------------------------------------------------
    def upsert_niche(self, niche) -> int:
        cur = self.conn.execute(
            "INSERT INTO niches (slug, name, language, dialect, tone, enabled,"
            " template_set, approval_required, requires_human_review, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(slug) DO NOTHING",
            (
                niche.slug, niche.name, niche.language, niche.dialect, niche.tone,
                1 if niche.enabled else 0, niche.template_set,
                1 if niche.approval_required else 0,
                1 if niche.requires_human_review else 0, utcnow(),
            ),
        )
        self.conn.commit()
        row = self.conn.execute(
            "SELECT id FROM niches WHERE slug = ?", (niche.slug,)
        ).fetchone()
        return row[0]

    def get_niche_id(self, slug: str):
        row = self.conn.execute(
            "SELECT id FROM niches WHERE slug = ?", (slug,)
        ).fetchone()
        return row[0] if row else None

    def upsert_account(self, account, niche_id: int) -> int:
        self.conn.execute(
            "INSERT INTO accounts (niche_id, platform, handle_placeholder,"
            " status, created_at) VALUES (?, ?, ?, ?, ?)",
            (niche_id, account.platform, account.handle_placeholder,
             account.status, utcnow()),
        )
        self.conn.commit()
        return self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    # -- ideas / topics ----------------------------------------------------
    def add_idea(self, niche_id: int, topic: str, topic_hash: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO ideas (niche_id, topic, topic_hash, status, created_at)"
            " VALUES (?, ?, ?, 'new', ?)",
            (niche_id, topic, topic_hash, utcnow()),
        )
        self.conn.commit()
        return cur.lastrowid

    def topic_used(self, topic_hash: str) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM topics_used WHERE topic_hash = ?", (topic_hash,)
            ).fetchone()
            is not None
        )

    def mark_topic_used(self, topic_hash: str, video_id=None) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO topics_used (topic_hash, video_id, used_at)"
            " VALUES (?, ?, ?)",
            (topic_hash, video_id, utcnow()),
        )
        if video_id is not None:
            self.conn.execute(
                "UPDATE topics_used SET video_id = ? WHERE topic_hash = ?",
                (video_id, topic_hash),
            )
        self.conn.commit()

    def source_exists(self, url: str) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM sources WHERE url = ?", (url,)
            ).fetchone()
            is not None
        )

    def asset_exists(self, video_id, kind: str) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM assets WHERE video_id = ? AND kind = ?",
                (video_id, kind),
            ).fetchone()
            is not None
        )

    def quota_exists(self, provider: str, metric: str) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM quota_usage WHERE provider = ? AND metric = ?",
                (provider, metric),
            ).fetchone()
            is not None
        )

    # -- sources / scripts / captions / assets / videos --------------------
    def add_source(self, video_id, kind, url, data_date=None, reference_text=None, licence=None):
        cur = self.conn.execute(
            "INSERT INTO sources (video_id, kind, url, retrieved_at, data_date,"
            " reference_text, licence) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (video_id, kind, url, utcnow(), data_date, reference_text, licence),
        )
        self.conn.commit()
        return cur.lastrowid

    def add_script(self, video_id, version, text, model=None, verification_status="mock"):
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO scripts (video_id, version, text, model,"
            " verification_status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (video_id, version, text, model, verification_status, utcnow()),
        )
        self.conn.commit()
        return cur.lastrowid

    def add_caption(self, video_id, version, text, hashtags=None):
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO captions (video_id, version, text, hashtags,"
            " created_at) VALUES (?, ?, ?, ?, ?)",
            (video_id, version, text, hashtags, utcnow()),
        )
        self.conn.commit()
        return cur.lastrowid

    def add_asset(self, video_id, kind, provider, provider_url=None, licence=None,
                  attribution=None, local_path=None, sha256=None):
        cur = self.conn.execute(
            "INSERT INTO assets (video_id, kind, provider, provider_url, licence,"
            " attribution, local_path, sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (video_id, kind, provider, provider_url, licence, attribution,
             local_path, sha256),
        )
        self.conn.commit()
        return cur.lastrowid

    def create_video(self, niche_id, title, sha256, account_id=None, status="draft",
                     template=None, voice=None):
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO videos (niche_id, account_id, title, sha256,"
            " status, template, voice, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (niche_id, account_id, title, sha256, status, template, voice, utcnow()),
        )
        self.conn.commit()
        row = self.conn.execute(
            "SELECT id FROM videos WHERE sha256 = ?", (sha256,)
        ).fetchone()
        return row[0]

    def get_video(self, video_id: int):
        return self.conn.execute(
            "SELECT * FROM videos WHERE id = ?", (video_id,)
        ).fetchone()

    def get_video_by_sha(self, sha256: str):
        row = self.conn.execute(
            "SELECT id FROM videos WHERE sha256 = ?", (sha256,)
        ).fetchone()
        return row[0] if row else None

    def set_video_status(self, video_id: int, status: str) -> None:
        self.conn.execute(
            "UPDATE videos SET status = ? WHERE id = ?", (status, video_id)
        )
        self.conn.commit()

    # -- approvals ----------------------------------------------------------
    def create_approval(self, video_id, decision_id, callback_nonce, script_version,
                        caption_version, video_sha256, status="pending"):
        cur = self.conn.execute(
            "INSERT INTO approvals (video_id, decision_id, callback_nonce,"
            " script_version, caption_version, video_sha256, status, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (video_id, decision_id, callback_nonce, script_version,
             caption_version, video_sha256, status, utcnow()),
        )
        self.conn.commit()
        return cur.lastrowid

    def get_approval_by_decision(self, decision_id: str):
        return self.conn.execute(
            "SELECT * FROM approvals WHERE decision_id = ?", (decision_id,)
        ).fetchone()

    def get_approval_by_video(self, video_id: int):
        return self.conn.execute(
            "SELECT * FROM approvals WHERE video_id = ?", (video_id,)
        ).fetchone()

    def update_approval(self, decision_id, status, decided_by=None, note=None):
        self.conn.execute(
            "UPDATE approvals SET status = ?, decided_by = ?, decided_at = ?,"
            " note = ? WHERE decision_id = ?",
            (status, decided_by, utcnow(), note, decision_id),
        )
        self.conn.commit()

    def reissue_approval(self, video_id, decision_id, callback_nonce,
                         script_version, caption_version, video_sha256,
                         telegram_message_id=None):
        """Void a pending approval and bind a fresh decision to the video.

        approvals.video_id is UNIQUE, so a re-send after a stale video
        updates the same row instead of inserting a second one. The old
        decision_id and nonce stop resolving, which voids the old buttons.
        Only a pending approval may be reissued; decided rows are final.
        """
        row = self.get_approval_by_video(video_id)
        if row is None:
            raise ValueError(f"no approval for video {video_id}")
        if row["status"] != "pending":
            raise ValueError(
                f"approval for video {video_id} already decided as "
                f"{row['status']}; it cannot be reissued"
            )
        self.conn.execute(
            "UPDATE approvals SET decision_id = ?, callback_nonce = ?,"
            " script_version = ?, caption_version = ?, video_sha256 = ?,"
            " telegram_message_id = ?, decided_by = NULL, decided_at = NULL,"
            " note = NULL WHERE video_id = ?",
            (decision_id, callback_nonce, script_version, caption_version,
             video_sha256, telegram_message_id, video_id),
        )
        self.conn.commit()
        return self.get_approval_by_decision(decision_id)

    def set_approval_message_id(self, decision_id, telegram_message_id):
        self.conn.execute(
            "UPDATE approvals SET telegram_message_id = ? WHERE decision_id = ?",
            (telegram_message_id, decision_id),
        )
        self.conn.commit()

    # -- scripts / captions / sources / assets (review reads) --------------
    def get_latest_script(self, video_id):
        return self.conn.execute(
            "SELECT * FROM scripts WHERE video_id = ?"
            " ORDER BY version DESC LIMIT 1",
            (video_id,),
        ).fetchone()

    def get_latest_caption_version(self, video_id):
        row = self.conn.execute(
            "SELECT MAX(version) FROM captions WHERE video_id = ?",
            (video_id,),
        ).fetchone()
        return row[0] if row else None

    def get_latest_caption(self, video_id):
        return self.conn.execute(
            "SELECT * FROM captions WHERE video_id = ?"
            " ORDER BY version DESC LIMIT 1",
            (video_id,),
        ).fetchone()

    def list_sources(self, video_id):
        return self.conn.execute(
            "SELECT * FROM sources WHERE video_id = ? ORDER BY id",
            (video_id,),
        ).fetchall()

    def get_asset(self, video_id, kind):
        return self.conn.execute(
            "SELECT * FROM assets WHERE video_id = ? AND kind = ?"
            " ORDER BY id DESC LIMIT 1",
            (video_id, kind),
        ).fetchone()

    # -- publish log ---------------------------------------------------------
    def add_publish_log(self, video_id, decision_id, platform, status, **extra):
        cur = self.conn.execute(
            "INSERT INTO publish_log (video_id, decision_id, platform,"
            " instagram_media_id, container_id, public_url, status, published_at,"
            " error_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (video_id, decision_id, platform, extra.get("instagram_media_id"),
             extra.get("container_id"), extra.get("public_url"), status,
             extra.get("published_at"), extra.get("error_json")),
        )
        self.conn.commit()
        return cur.lastrowid

    def get_publish_log_by_decision(self, decision_id: str):
        return self.conn.execute(
            "SELECT * FROM publish_log WHERE decision_id = ?",
            (decision_id,),
        ).fetchone()

    def get_publish_log_by_video(self, video_id: int):
        return self.conn.execute(
            "SELECT * FROM publish_log WHERE video_id = ?"
            " ORDER BY id DESC LIMIT 1",
            (video_id,),
        ).fetchone()

    def update_publish_log(self, decision_id: str, status: str, **extra):
        """Update the publish row for one decision (retry / resume).

        publish_log.decision_id is UNIQUE, so a retry updates the same
        row instead of inserting a second one."""
        fields = {"status": status}
        for key in ("instagram_media_id", "container_id", "public_url",
                    "published_at", "error_json"):
            if key in extra:
                fields[key] = extra[key]
        assignments = ", ".join(f"{key} = ?" for key in fields)
        self.conn.execute(
            f"UPDATE publish_log SET {assignments} WHERE decision_id = ?",
            (*fields.values(), decision_id),
        )
        self.conn.commit()
        return self.get_publish_log_by_decision(decision_id)

    # -- jobs ------------------------------------------------------------------
    def get_job(self, job_key: str):
        return self.conn.execute(
            "SELECT * FROM jobs WHERE job_key = ?", (job_key,)
        ).fetchone()

    def create_job(self, job_key: str, kind: str, payload_json=None):
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO jobs (job_key, kind, state, payload_json,"
            " attempts, created_at, updated_at) VALUES (?, ?, 'pending', ?, 0, ?, ?)",
            (job_key, kind, payload_json, utcnow(), utcnow()),
        )
        self.conn.commit()
        return self.get_job(job_key)

    def update_job(self, job_key: str, state: str, attempts=None, last_error=None,
                   next_retry_at=None):
        if attempts is None:
            row = self.get_job(job_key)
            attempts = row["attempts"] if row else 0
        self.conn.execute(
            "UPDATE jobs SET state = ?, attempts = ?, last_error = ?,"
            " next_retry_at = ?, updated_at = ? WHERE job_key = ?",
            (state, attempts, last_error, next_retry_at, utcnow(), job_key),
        )
        self.conn.commit()

    def list_jobs(self, prefix: str):
        return self.conn.execute(
            "SELECT job_key, kind, state, attempts, last_error FROM jobs"
            " WHERE job_key LIKE ? ORDER BY job_key",
            (prefix + "%",),
        ).fetchall()

    # -- telegram state / processed callbacks (Phase 6) --------------------
    def get_state(self, key: str):
        row = self.conn.execute(
            "SELECT value FROM telegram_state WHERE key = ?", (key,)
        ).fetchone()
        return row[0] if row else None

    def set_state(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO telegram_state (key, value, updated_at)"
            " VALUES (?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (key, value, utcnow()),
        )
        self.conn.commit()

    def get_processed_callback(self, callback_query_id: str):
        return self.conn.execute(
            "SELECT * FROM processed_callbacks WHERE callback_query_id = ?",
            (callback_query_id,),
        ).fetchone()

    def record_processed_callback(self, callback_query_id: str, update_id,
                                  decision_id, action, reviewer_id, result: str):
        self.conn.execute(
            "INSERT INTO processed_callbacks (callback_query_id, update_id,"
            " decision_id, action, reviewer_id, result, processed_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (callback_query_id, update_id, decision_id, action,
             reviewer_id, result, utcnow()),
        )
        self.conn.commit()

    def count_processed_callbacks(self) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM processed_callbacks"
        ).fetchone()[0]

    # -- idempotency / errors / analytics / quota ------------------------------
    def add_idempotency_key(self, key: str, request_hash: str, status="done",
                            response_json=None):
        self.conn.execute(
            "INSERT OR IGNORE INTO idempotency_keys (key, request_hash, status,"
            " response_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (key, request_hash, status, response_json, utcnow()),
        )
        self.conn.commit()

    def get_idempotency_key(self, key: str):
        return self.conn.execute(
            "SELECT * FROM idempotency_keys WHERE key = ?", (key,)
        ).fetchone()

    def add_error(self, stage: str, message: str, job_id=None):
        self.conn.execute(
            "INSERT INTO errors (job_id, stage, message, created_at)"
            " VALUES (?, ?, ?, ?)",
            (job_id, stage, message, utcnow()),
        )
        self.conn.commit()

    def add_analytics(self, video_id, platform, metric, value):
        self.conn.execute(
            "INSERT INTO analytics (video_id, platform, metric, value, measured_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (video_id, platform, metric, value, utcnow()),
        )
        self.conn.commit()

    def add_quota_usage(self, provider, metric, used, limit_hint=None):
        self.conn.execute(
            "INSERT INTO quota_usage (provider, metric, used, limit_hint, measured_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (provider, metric, used, limit_hint, utcnow()),
        )
        self.conn.commit()
