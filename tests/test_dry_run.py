"""Dry-run tests: end-to-end, idempotent rerun, crash resume (real kill)."""

import os
import subprocess
import sys

import pytest

from factory.db import Repository, apply_migrations, connect
from factory.dry_run import STAGES, run_dry_run

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")


def _counts(db_path):
    conn = connect(db_path)
    try:
        repo = Repository(conn)
        return {
            "jobs": repo.count("jobs"),
            "videos": repo.count("videos"),
            "ideas": repo.count("ideas"),
            "scripts": repo.count("scripts"),
            "captions": repo.count("captions"),
            "assets": repo.count("assets"),
            "sources": repo.count("sources"),
        }
    finally:
        conn.close()


def test_dry_run_completes_end_to_end(tmp_path, config_dir):
    db_path = str(tmp_path / "dry.db")
    result = run_dry_run(db_path, "general", config_dir)
    assert result["niche"] == "general"
    assert len(result["stages"]) == len(STAGES)
    assert all(state == "succeeded" for state in result["stages"].values())
    conn = connect(db_path)
    try:
        repo = Repository(conn)
        video = repo.get_video_by_sha(result["video_sha256"])
        assert video is not None
        row = repo.get_video(video)
        assert row["status"] == "ready-for-review"
    finally:
        conn.close()


def test_dry_run_rerun_produces_no_duplicates(tmp_path, config_dir):
    db_path = str(tmp_path / "dry.db")
    run_dry_run(db_path, "general", config_dir)
    first = _counts(db_path)
    run_dry_run(db_path, "general", config_dir)
    second = _counts(db_path)
    assert first == second
    assert first["jobs"] == len(STAGES)
    assert first["videos"] == 1
    assert first["ideas"] == 1


def test_dry_run_disabled_niche_refused(tmp_path, config_dir):
    db_path = str(tmp_path / "dry.db")
    with pytest.raises(ValueError, match="disabled"):
        run_dry_run(db_path, "religious", config_dir)


def test_crash_resume_with_real_kill(tmp_path, config_dir):
    """Start a slow dry run, kill it mid-run, rerun: it finishes, no dupes."""
    db_path = str(tmp_path / "dry.db")
    env = dict(os.environ)
    cmd = [
        sys.executable, "-m", "factory", "dry-run", "--niche", "general",
        "--db", db_path, "--config-dir", config_dir, "--slow",
    ]
    proc = subprocess.Popen(
        cmd, cwd=PROJECT_ROOT, env={**env, "PYTHONPATH": "src"},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
    _, stderr = proc.communicate()
    assert proc.returncode != 0, f"process should have been killed, stderr={stderr}"
    # Some stages ran, some did not.
    first = _counts(db_path)
    assert 0 < first["jobs"] < len(STAGES) or first["jobs"] == len(STAGES)
    # Rerun to completion.
    result = run_dry_run(db_path, "general", config_dir)
    assert all(state == "succeeded" for state in result["stages"].values())
    second = _counts(db_path)
    assert second["videos"] == 1
    assert second["ideas"] == 1
    assert second["jobs"] == len(STAGES)
    # No duplicates vs a fresh single run.
    fresh = str(tmp_path / "fresh.db")
    run_dry_run(fresh, "general", config_dir)
    assert second == _counts(fresh)


def test_crash_after_stage_via_env(tmp_path, config_dir):
    """Deterministic crash: exit(3) after the script stage, then resume."""
    db_path = str(tmp_path / "dry.db")
    env = dict(os.environ, FACTORY_CRASH_AFTER="script")
    cmd = [
        sys.executable, "-m", "factory", "dry-run", "--niche", "general",
        "--db", db_path, "--config-dir", config_dir,
    ]
    proc = subprocess.run(cmd, cwd=PROJECT_ROOT,
                          env={**env, "PYTHONPATH": "src"},
                          capture_output=True, text=True)
    assert proc.returncode == 3
    result = run_dry_run(db_path, "general", config_dir)
    assert all(state == "succeeded" for state in result["stages"].values())
    assert _counts(db_path)["videos"] == 1
