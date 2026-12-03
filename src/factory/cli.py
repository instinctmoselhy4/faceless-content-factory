"""CLI — foundation commands only: dry-run, migrate, backup, restore."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))

from factory.approval import DEFAULT_ALLOWLIST  # noqa: E402
from factory.backup import backup_database, restore_database  # noqa: E402
from factory.db import Repository, apply_migrations, connect  # noqa: E402
from factory.dry_run import run_dry_run  # noqa: E402
from factory.instagram import InstagramError, InstagramGraphClient  # noqa: E402
from factory.mocks import MockInstagramClient, MockTelegramClient  # noqa: E402
from factory.produce import produce_video  # noqa: E402
from factory.publish import (  # noqa: E402
    PublishError,
    publish_status,
    publish_video,
)
from factory.review import (  # noqa: E402
    ReviewError,
    poll_once,
    review_status,
    send_for_review,
)
from factory.telegram import TelegramBotClient, TelegramError  # noqa: E402


def _instagram_client(args):
    """Build the Instagram client: mock for offline runs, real otherwise."""
    if getattr(args, "mock", False):
        return MockInstagramClient()
    token = os.environ.get("INSTAGRAM_ACCESS_TOKEN")
    user_id = os.environ.get("INSTAGRAM_USER_ID")
    if not token or not user_id:
        print("error: INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID must "
              "both be set (see .env.example); use --mock for an offline "
              "run", file=sys.stderr)
        return None
    return InstagramGraphClient(token, user_id)


def _default_db() -> str:
    return os.path.join(PROJECT_ROOT, "data", "factory.db")


def _default_config() -> str:
    return os.path.join(PROJECT_ROOT, "config")


def _review_client(args):
    """Build the Telegram client: mock for offline runs, real otherwise."""
    if getattr(args, "mock", False):
        updates = []
        if getattr(args, "updates_file", None):
            with open(args.updates_file, encoding="utf-8") as fh:
                updates = json.load(fh)
        return MockTelegramClient(updates=updates)
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        print("error: TELEGRAM_BOT_TOKEN is not set (see .env.example); "
              "use --mock for an offline run", file=sys.stderr)
        return None
    return TelegramBotClient(token)


def _reviewer(args):
    """Return (chat_id, allowlist). Real runs require TELEGRAM_REVIEWER_ID;
    mock runs default to the placeholder reviewer."""
    reviewer = getattr(args, "chat_id", None) or os.environ.get(
        "TELEGRAM_REVIEWER_ID")
    if reviewer:
        return reviewer, [reviewer]
    if getattr(args, "mock", False):
        return DEFAULT_ALLOWLIST[0], list(DEFAULT_ALLOWLIST)
    print("error: TELEGRAM_REVIEWER_ID is not set (see .env.example)",
          file=sys.stderr)
    return None, None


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

    p = sub.add_parser("review", help="Telegram approval loop")
    rp = p.add_subparsers(dest="review_command", required=True)
    s = rp.add_parser("send", help="send a video for Telegram review")
    s.add_argument("--video-id", type=int, required=True)
    s.add_argument("--db", default=None)
    s.add_argument("--chat-id", default=None,
                   help="reviewer chat id; default: TELEGRAM_REVIEWER_ID")
    s.add_argument("--mock", action="store_true",
                   help="offline run with the mock client (no network)")
    s = rp.add_parser("poll", help="collect Telegram callback decisions")
    s.add_argument("--once", action="store_true",
                   help="fetch unconfirmed updates once and stop")
    s.add_argument("--db", default=None)
    s.add_argument("--mock", action="store_true",
                   help="offline run with the mock client (no network)")
    s.add_argument("--updates-file", default=None,
                   help="with --mock: JSON file of updates to deliver")
    s = rp.add_parser("status", help="show a video's review state")
    s.add_argument("--video-id", type=int, required=True)
    s.add_argument("--db", default=None)

    p = sub.add_parser("publish", help="publish an approved video to Instagram")
    p.add_argument("--video-id", type=int, default=None,
                   help="video to publish (omit with the status subcommand)")
    p.add_argument("--db", default=None)
    p.add_argument("--mock", action="store_true",
                   help="offline run with the mock client (no network)")
    p.add_argument("--video-url-base", default=None,
                   help="public base URL for the video file; "
                   "default: INSTAGRAM_VIDEO_URL_BASE")
    p.add_argument("--poll-interval-seconds", type=int, default=60,
                   help="seconds between container polls (real runs)")
    p.add_argument("--max-polls", type=int, default=5,
                   help="max container polls before giving up")
    pp = p.add_subparsers(dest="publish_command")
    s = pp.add_parser("status", help="show a video's publish state")
    s.add_argument("--video-id", type=int, required=True)
    s.add_argument("--db", default=None)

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
    if args.command == "review":
        conn = connect(db_path)
        try:
            apply_migrations(conn)
            repo = Repository(conn)
            if args.review_command == "status":
                try:
                    info = review_status(repo, args.video_id)
                except ReviewError as exc:
                    print(f"error: {exc}", file=sys.stderr)
                    return 2
                print(f"video {info['video_id']}: {info['title']}")
                print(f"video status: {info['video_status']}")
                if info["approval"] is None:
                    print("approval: none (not sent for review)")
                else:
                    ap = info["approval"]
                    print(f"approval: {ap['status']} "
                          f"(decision {ap['decision_id']})")
                    print(f"decided_by: {ap['decided_by']} "
                          f"at {ap['decided_at']}")
                    print(f"telegram message: {ap['telegram_message_id']}")
                    print(f"script v{ap['script_version']} "
                          f"caption v{ap['caption_version']}")
                print(f"approval valid: {info['valid']}")
                return 0
            if args.review_command == "send":
                client = _review_client(args)
                if client is None:
                    return 2
                chat_id, allowlist = _reviewer(args)
                if chat_id is None:
                    return 2
                try:
                    result = send_for_review(
                        repo, client, args.video_id, chat_id, allowlist)
                except (ReviewError, TelegramError) as exc:
                    print(f"error: {exc}", file=sys.stderr)
                    return 2
                print(f"sent video {result['video_id']} for review")
                print(f"decision: {result['decision_id']}")
                print(f"video message: {result['video_message_id']} "
                      f"review message: {result['message_id']}")
                print(f"script v{result['script_version']} "
                      f"caption v{result['caption_version']}")
                print("status: pending (no reply is never approval)")
                return 0
            if args.review_command == "poll":
                if not args.once:
                    print("error: only --once polling is implemented in "
                          "this phase (continuous polling needs a host)",
                          file=sys.stderr)
                    return 2
                client = _review_client(args)
                if client is None:
                    return 2
                _, allowlist = _reviewer(args)
                if allowlist is None:
                    return 2
                result = poll_once(repo, client, allowlist)
                print(f"received: {result['received']} "
                      f"processed: {result['processed']} "
                      f"duplicates: {result['duplicates']} "
                      f"ignored: {result['ignored']}")
                print(f"offset: {result['offset']}")
                if result["error"]:
                    print(f"error: {result['error']}", file=sys.stderr)
                    return 1
                return 0
        finally:
            conn.close()
    if args.command == "publish":
        conn = connect(db_path)
        try:
            apply_migrations(conn)
            repo = Repository(conn)
            if getattr(args, "publish_command", None) == "status":
                try:
                    info = publish_status(repo, args.video_id)
                except PublishError as exc:
                    print(f"error: {exc}", file=sys.stderr)
                    return 2
                print(f"video {info['video_id']}: {info['title']}")
                print(f"video status: {info['video_status']}")
                if info["approval"] is None:
                    print("approval: none")
                else:
                    print(f"approval: {info['approval']['status']} "
                          f"(decision {info['approval']['decision_id']})")
                print(f"approval valid: {info['approval_valid']}")
                if info["publish"] is None:
                    print("publish: none")
                else:
                    pub = info["publish"]
                    print(f"publish: {pub['status']} "
                          f"container {pub['container_id']} "
                          f"media {pub['instagram_media_id']}")
                    print(f"public url: {pub['public_url']}")
                return 0
            if args.video_id is None:
                print("error: --video-id is required to publish",
                      file=sys.stderr)
                return 2
            client = _instagram_client(args)
            if client is None:
                return 2
            try:
                result = publish_video(
                    repo, client, args.video_id,
                    video_url_base=args.video_url_base,
                    poll_interval_s=args.poll_interval_seconds,
                    max_polls=args.max_polls,
                    sleep=(lambda s: None) if args.mock else time.sleep)
            except (PublishError, InstagramError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            print(f"video {result['video_id']}: {result['status']}")
            print(f"container: {result['container_id']} "
                  f"media: {result['instagram_media_id']}")
            print(f"public url: {result['public_url']}")
            if result.get("polls") is not None:
                print(f"polls: {result['polls']}")
            if result.get("reason"):
                print(f"reason: {result['reason']}")
            if result["status"] in ("published", "already_published"):
                return 0
            return 1
        finally:
            conn.close()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
