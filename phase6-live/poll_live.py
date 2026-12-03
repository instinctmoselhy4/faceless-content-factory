#!/usr/bin/env python3
"""Phase 6 live test, step 2: poll the real bot for the reviewer's tap.

Fetches unconfirmed updates (the /start is ignored, the callback is
handled), then prints the review status. Appends both to the transcript.

Run from the project root: python3 phase6-live/poll_live.py
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")

DB = os.path.join(ROOT, "data", "phase6-live.db")
STATE = os.path.join(ROOT, "phase6-live", "live-state.json")
TRANSCRIPT = os.path.join(ROOT, "phase6-live", "transcript.txt")


def run_cli(*args, env_extra):
    env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"), **env_extra)
    proc = subprocess.run(
        [sys.executable, "-m", "factory"] + list(args),
        cwd=ROOT, env=env, capture_output=True, text=True)
    print(f"$ factory {' '.join(args)}")
    print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, end="", file=sys.stderr)
    if proc.returncode != 0:
        raise SystemExit(f"command failed ({proc.returncode}): {args}")
    return proc.stdout


def main():
    from dynamic_credentials import dynamic_credential_entry
    with open(STATE, encoding="utf-8") as fh:
        state = json.load(fh)
    surrogate = str(dynamic_credential_entry("custom.telegram")["surrogate"]).strip()
    reviewer_id = os.environ.get("TELEGRAM_REVIEWER_ID")
    if not reviewer_id:
        raise SystemExit("TELEGRAM_REVIEWER_ID is not set")
    env_extra = {"TELEGRAM_BOT_TOKEN": surrogate,
                 "TELEGRAM_REVIEWER_ID": reviewer_id}
    poll_out = run_cli("review", "poll", "--once", "--db", DB, env_extra=env_extra)
    status_out = run_cli("review", "status", "--video-id", str(state["video_id"]),
                         "--db", DB, env_extra=env_extra)
    with open(TRANSCRIPT, "a", encoding="utf-8") as fh:
        fh.write("\n--- poll ---\n")
        fh.write(poll_out)
        fh.write("\n--- status ---\n")
        fh.write(status_out)


if __name__ == "__main__":
    main()
