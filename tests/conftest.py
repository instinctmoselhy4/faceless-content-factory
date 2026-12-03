"""Shared fixtures: temp DB + temp config dir, no network."""

import os
import shutil
import sys

import pytest

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))

from factory.db import Repository, apply_migrations, connect  # noqa: E402


@pytest.fixture()
def db_path(tmp_path):
    return str(tmp_path / "test.db")


@pytest.fixture()
def repo(db_path):
    conn = connect(db_path)
    apply_migrations(conn)
    yield Repository(conn)
    conn.close()


@pytest.fixture()
def config_dir(tmp_path):
    """A config dir with the real general niche + placeholder account."""
    src = os.path.join(PROJECT_ROOT, "config")
    dst = tmp_path / "config"
    shutil.copytree(src, dst)
    return str(dst)


@pytest.fixture()
def niche_id(repo):
    from factory.config import load_all_niches

    niches = load_all_niches(os.path.join(PROJECT_ROOT, "config", "niches"))
    return repo.upsert_niche(niches["general"])
