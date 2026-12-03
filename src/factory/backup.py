"""Backup and restore.

Backup uses VACUUM INTO (never copy a live .db file) and verifies the copy
with PRAGMA integrity_check. Restore uses the sqlite3 online backup API
from the verified snapshot into a fresh database file.
"""

from __future__ import annotations

import os
import sqlite3


def _quote_path(path: str) -> str:
    # VACUUM INTO takes a literal, not a bound parameter.
    return "'" + path.replace("'", "''") + "'"


def backup_database(db_path: str, backup_path: str) -> str:
    """Create a consistent snapshot. Returns 'ok' after integrity_check."""
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"database not found: {db_path}")
    if os.path.exists(backup_path):
        os.remove(backup_path)
    src = sqlite3.connect(db_path)
    try:
        result = src.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"source integrity_check failed: {result}")
        src.execute(f"VACUUM INTO {_quote_path(os.path.abspath(backup_path))}")
    finally:
        src.close()
    check = sqlite3.connect(backup_path)
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if result != "ok":
        raise RuntimeError(f"backup integrity_check failed: {result}")
    return "ok"


def restore_database(backup_path: str, target_path: str, overwrite: bool = False) -> str:
    """Restore a verified snapshot into a fresh database file."""
    if not os.path.exists(backup_path):
        raise FileNotFoundError(f"backup not found: {backup_path}")
    if os.path.exists(target_path) and not overwrite:
        raise FileExistsError(f"target already exists: {target_path}")
    if os.path.exists(target_path):
        os.remove(target_path)
    src = sqlite3.connect(backup_path)
    try:
        result = src.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"backup integrity_check failed: {result}")
        dst = sqlite3.connect(target_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    check = sqlite3.connect(target_path)
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if result != "ok":
        raise RuntimeError(f"restored integrity_check failed: {result}")
    return "ok"
