#!/usr/bin/env python3
"""Phase 6 live test, step 1: send the Phase 5 video for real review.

Seeds a fresh DB from output/produce-general-3.mp4 (the verified Phase 5
demo video) and runs the real CLI `review send` against the live bot.
The bot token reaches the CLI as the custom.telegram surrogate via the
TELEGRAM_BOT_TOKEN env var; egress swaps it for the real token.
The reviewer is the user (Telegram id from TELEGRAM_REVIEWER_ID, learned
from his /start to the bot).

After this runs, the user taps approve/reject/changes in Telegram, then
run phase6-live/poll_live.py to collect the callback.

Run from the project root: python3 phase6-live/send_live.py
"""
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")

VIDEO = os.path.join(ROOT, "output", "produce-general-3.mp4")
VERIFICATION = os.path.join(ROOT, "output", "produce-general-3-verification.json")
DB = os.path.join(ROOT, "data", "phase6-live.db")
STATE = os.path.join(ROOT, "phase6-live", "live-state.json")
TRANSCRIPT = os.path.join(ROOT, "phase6-live", "transcript.txt")
REVIEWER_ID = os.environ.get("TELEGRAM_REVIEWER_ID")
if not REVIEWER_ID:
    raise SystemExit("TELEGRAM_REVIEWER_ID is not set")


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
    from factory.config import load_all_niches
    from factory.db import Repository, apply_migrations, connect

    surrogate = str(dynamic_credential_entry("custom.telegram")["surrogate"]).strip()
    env_extra = {"TELEGRAM_BOT_TOKEN": surrogate,
                 "TELEGRAM_REVIEWER_ID": REVIEWER_ID}

    if os.path.exists(DB):
        os.remove(DB)
    with open(VIDEO, "rb") as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    conn = connect(DB)
    apply_migrations(conn)
    repo = Repository(conn)
    niches = load_all_niches(os.path.join(ROOT, "config", "niches"))
    niche_id = repo.upsert_niche(niches["general"])
    video_id = repo.create_video(
        niche_id, "لماذا ننسى الأحلام", sha, status="ready-for-review",
        template="general", voice="mock-voice-ar-eg-1")
    with open(os.path.join(ROOT, "phase5-demo", "script_verified.txt"),
              encoding="utf-8") as fh:
        script_text = fh.read()
    repo.add_script(video_id, 1, script_text, model="mock",
                    verification_status="verified")
    repo.add_caption(video_id, 1, "لماذا ننسى الأحلام",
                     hashtags="#معلومة #تعلم")
    repo.add_asset(video_id, "video", "local", local_path=VIDEO, sha256=sha)
    with open(VERIFICATION, encoding="utf-8") as fh:
        verification = json.load(fh)
    for result in verification["results"]:
        if result["status"] == "verified":
            repo.add_source(video_id, result["claim"].get("kind", "general"),
                            result["source"], data_date=result.get("data_date"))
    conn.close()
    print(f"video {video_id} registered, sha256 {sha[:16]}…")

    out = run_cli("review", "send", "--video-id", str(video_id),
                  "--db", DB, env_extra=env_extra)
    decision_id = [ln.split(": ", 1)[1].strip()
                   for ln in out.splitlines()
                   if ln.startswith("decision: ")][0]
    message_id = [ln.split("review message: ", 1)[1].strip()
                  for ln in out.splitlines()
                  if "review message:" in ln][0]
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump({"video_id": video_id, "decision_id": decision_id,
                   "review_message_id": message_id,
                   "reviewer_id": REVIEWER_ID, "db": DB},
                  fh, ensure_ascii=False, indent=2)
    with open(TRANSCRIPT, "w", encoding="utf-8") as fh:
        fh.write("Phase 6 live test — send step\n")
        fh.write(f"video {video_id}, sha256 {sha}\n")
        fh.write(f"decision {decision_id}\n")
        fh.write(f"review message id {message_id}\n")
        fh.write("waiting for the reviewer to tap a button in Telegram\n")
    print(f"decision_id: {decision_id}")
    print(f"review message id: {message_id}")
    print(f"state saved to {STATE}")


if __name__ == "__main__":
    main()
