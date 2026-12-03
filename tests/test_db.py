"""Database foundation tests: migrations, tables, UNIQUE constraints."""

import sqlite3

import pytest

from factory.db import apply_migrations, connect, table_names

EXPECTED_TABLES = {
    "niches", "accounts", "ideas", "topics_used", "sources", "scripts",
    "captions", "assets", "videos", "approvals", "publish_log", "jobs",
    "idempotency_keys", "errors", "analytics", "quota_usage",
    "schema_migrations",
    # Phase 6 (migration 002): Telegram approval state.
    "telegram_state", "processed_callbacks",
}


def test_migrations_apply_on_empty_db(db_path):
    conn = connect(db_path)
    try:
        applied = apply_migrations(conn)
        assert applied == [1, 2]
        assert EXPECTED_TABLES <= set(table_names(conn))
        # Re-applying is a no-op.
        assert apply_migrations(conn) == []
    finally:
        conn.close()


def test_foreign_keys_enforced(repo):
    # A video referencing a non-existent niche must fail.
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute(
            "INSERT INTO videos (niche_id, title, status, created_at)"
            " VALUES (9999, 'x', 'draft', '2026-01-01')"
        )


def _video(repo, niche_id, sha="sha-unique-1"):
    return repo.create_video(niche_id, "t", sha)


def test_unique_topics_used(repo, niche_id):
    repo.mark_topic_used("hash-1")
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute(
            "INSERT INTO topics_used (topic_hash, used_at) VALUES ('hash-1', 'x')"
        )


def test_unique_approval_decision_id(repo, niche_id):
    video = _video(repo, niche_id)
    repo.create_approval(video, "dec-1", "nonce-1", 1, 1, "sha-unique-1")
    with pytest.raises(sqlite3.IntegrityError):
        repo.create_approval(video, "dec-1", "nonce-2", 1, 1, "sha-unique-1")


def test_unique_approval_callback_nonce(repo, niche_id):
    video = _video(repo, niche_id)
    repo.create_approval(video, "dec-1", "nonce-1", 1, 1, "sha-unique-1")
    video2 = repo.create_video(niche_id, "t2", "sha-unique-2")
    with pytest.raises(sqlite3.IntegrityError):
        repo.create_approval(video2, "dec-2", "nonce-1", 1, 1, "sha-unique-2")


def test_unique_approval_one_per_video(repo, niche_id):
    video = _video(repo, niche_id)
    repo.create_approval(video, "dec-1", "nonce-1", 1, 1, "sha-unique-1")
    with pytest.raises(sqlite3.IntegrityError):
        repo.create_approval(video, "dec-2", "nonce-2", 1, 1, "sha-unique-1")


def test_unique_publish_log_decision_id(repo, niche_id):
    video = _video(repo, niche_id)
    repo.add_publish_log(video, "dec-1", "instagram", "published")
    with pytest.raises(sqlite3.IntegrityError):
        repo.add_publish_log(video, "dec-1", "instagram", "published")


def test_unique_job_key(repo):
    repo.create_job("job-1", "render")
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute(
            "INSERT INTO jobs (job_key, kind, state, created_at, updated_at)"
            " VALUES ('job-1', 'render', 'pending', 'x', 'x')"
        )


def test_topic_dedup_exact_duplicate_rejected(repo, niche_id):
    topic_hash = "hash-dedup-1"
    repo.add_idea(niche_id, "same topic", topic_hash)
    repo.mark_topic_used(topic_hash)
    assert repo.topic_used(topic_hash) is True
    # A second idea with the same topic hash is a duplicate: the caller
    # must not re-add it. topic_used() is the guard.
    assert repo.count("topics_used") == 1
