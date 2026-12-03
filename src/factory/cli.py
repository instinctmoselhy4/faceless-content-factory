"""CLI — foundation commands only: dry-run, migrate, backup, restore."""

from __future__ import annotations

import argparse
import os
import sys

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))

from factory.backup import backup_database, restore_database  # noqa: E402
from factory.db import apply_migrations, connect  # noqa: E402
from factory.dry_run import run_dry_run  # noqa: E402


def _default_db() -> str:
    return os.path.join(PROJECT_ROOT, "data", "factory.db")


def _default_config() -> str:
    return os.path.join(PROJECT_ROOT, "config")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="factory")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("dry-run", help="run the full pipeline with mocks")
    p.add_argument("--niche", default="general")
    p.add_argument("--db", default=None)
    p.add_argument("--config-dir", default=None)
    p.add_argument("--slow", action="store_true",
                   help="sleep briefly per stage (crash testing)")

    p = sub.add_parser("migrate", help="apply pending migrations")
    p.add_argument("--db", default=None)

    p = sub.add_parser("backup", help="snapshot the database (VACUUM INTO)")
    p.add_argument("--db", default=None)
    p.add_argument("--to", required=True)

    p = sub.add_parser("restore", help="restore a snapshot into a fresh DB")
    p.add_argument("--from", dest="src", required=True)
    p.add_argument("--to", required=True)

    args = parser.parse_args(argv)
    db_path = args.db or _default_db() if hasattr(args, "db") else _default_db()

    if args.command == "dry-run":
        result = run_dry_run(
            db_path, args.niche, args.config_dir or _default_config(),
            slow=args.slow,
        )
        for key in sorted(result["stages"]):
            print(f"{key}: {result['stages'][key]}")
        print(f"run {result['run_id']} ready for review")
        print(f"video sha256: {result['video_sha256']}")
        return 0
    if args.command == "migrate":
        conn = connect(db_path)
        try:
            applied = apply_migrations(conn)
        finally:
            conn.close()
        print(f"applied migrations: {applied}")
        return 0
    if args.command == "backup":
        print(backup_database(db_path, args.to))
        return 0
    if args.command == "restore":
        print(restore_database(args.src, args.to))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
