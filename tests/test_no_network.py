"""No-network guarantee: the dry run must work with sockets disabled."""

import socket

import pytest

from factory.dry_run import run_dry_run


def test_dry_run_with_sockets_blocked(tmp_path, config_dir, monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    db_path = str(tmp_path / "dry.db")
    result = run_dry_run(db_path, "general", config_dir)
    assert all(state == "succeeded" for state in result["stages"].values())


def test_mocks_use_no_network_modules():
    """Mock providers must not reference socket/requests/urllib."""
    import inspect

    import factory.mocks as mocks

    source = inspect.getsource(mocks)
    for token in ("socket", "requests", "urllib", "http.client"):
        assert token not in source
