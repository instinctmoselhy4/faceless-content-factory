"""Backup / restore tests."""

import os

from factory.backup import backup_database, restore_database
from factory.db import Repository, apply_migrations, connect
from factory.dry_run import run_dry_run


def test_backup_integrity_and_restore(tmp_path, config_dir):
    db_path = str(tmp_path / "orig.db")
    run_dry_run(db_path, "general", config_dir)
    backup_path = str(tmp_path / "snap.db")
    assert backup_database(db_path, backup_path) == "ok"

    restored_path = str(tmp_path / "restored.db")
    assert restore_database(backup_path, restored_path) == "ok"

    conn = connect(restored_path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        repo = Repository(conn)
        assert repo.count("jobs") == 9
        assert repo.count("videos") == 1
    finally:
        conn.close()


def test_job_resumes_from_restored_db(tmp_path, config_dir):
    """A job can resume from a restored snapshot: rerun the dry run on
    the restored DB and it completes with no duplicates."""
    db_path = str(tmp_path / "orig.db")
    run_dry_run(db_path, "general", config_dir)
    backup_path = str(tmp_path / "snap.db")
    backup_database(db_path, backup_path)
    restored_path = str(tmp_path / "restored.db")
    restore_database(backup_path, restored_path)
    result = run_dry_run(restored_path, "general", config_dir)
    assert all(state == "succeeded" for state in result["stages"].values())
    conn = connect(restored_path)
    try:
        repo = Repository(conn)
        assert repo.count("jobs") == 9
        assert repo.count("videos") == 1
    finally:
        conn.close()


def test_restore_refuses_existing_target(tmp_path, config_dir):
    db_path = str(tmp_path / "orig.db")
    run_dry_run(db_path, "general", config_dir)
    backup_path = str(tmp_path / "snap.db")
    backup_database(db_path, backup_path)
    import pytest

    with pytest.raises(FileExistsError):
        restore_database(backup_path, db_path)
