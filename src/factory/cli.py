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
from factory.produce import produce_video  # noqa: E402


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

    p = sub.add_parser("produce", help="produce a real video (local placeholders)")
    p.add_argument("--niche", default="general")
    p.add_argument("--topic", required=True)
    p.add_argument("--script-file", default=None,
                   help="one subtitle cue per line; default: mock script from topic")
    p.add_argument("--footage", default=None,
                   help="local footage file; default: generated test pattern")
    p.add_argument("--claims-file", default=None,
                   help="JSON list of claims to verify before render")
    p.add_argument("--offline", action="store_true",
                   help="do not touch the network during verification")
    p.add_argument("--cross-check-quran", action="store_true",
                   help="also cross-check Quran quotes against live APIs")
    p.add_argument("--db", default=None)
    p.add_argument("--config-dir", default=None)
    p.add_argument("--out-dir", default=None)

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
    if args.command == "produce":
        script_lines = None
        if args.script_file:
            with open(args.script_file, encoding="utf-8") as fh:
                script_lines = [ln.strip() for ln in fh if ln.strip()]
            if not script_lines:
                print("error: script file has no cues", file=sys.stderr)
                return 2
        result = produce_video(
            db_path, args.niche, args.config_dir or _default_config(),
            args.topic, script_lines=script_lines,
            footage_path=args.footage, out_dir=args.out_dir,
            claims_file=args.claims_file, allow_network=not args.offline,
            cross_check_quran=args.cross_check_quran)
        print(f"run {result['run_key']}")
        print(f"video: {result['path']}")
        print(f"duration: {result['duration']:.1f}s  size: "
              f"{result['size_bytes'] / (1024 * 1024):.1f} MB  voice: {result['voice']}")
        print(f"sha256: {result['sha256']}")
        for check in result["qc"]:
            print(f"qc {'PASS' if check['passed'] else 'FAIL'} "
                  f"{check['name']}: {check['detail']}")
        if result["verification"] is not None:
            for vr in result["verification"]["results"]:
                print(f"verify {vr['status']} {vr['claim'].get('kind')}: "
                      f"{vr['detail']} [{vr['source']}]")
        print(f"status: {result['status']}")
        return 0 if result["status"] == "ready-for-review" else 1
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
