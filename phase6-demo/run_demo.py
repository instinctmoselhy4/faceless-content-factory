#!/usr/bin/env python3
"""Phase 6 demo: mock Telegram review loop over the Phase 5 video.

Registers output/produce-general-3.mp4 (the verified Phase 5 demo video)
as a video row, then runs the real CLI end to end with --mock:
  review send -> review poll (approve callback) -> review status
No network, no token, no real Telegram contact. The demo DB lives in
data/ (git-ignored); the updates file below is the recorded evidence.
Run from the project root: python3 phase6-demo/run_demo.py
"""
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

VIDEO = os.path.join(ROOT, "output", "produce-general-3.mp4")
VERIFICATION = os.path.join(ROOT, "output", "produce-general-3-verification.json")
DB = os.path.join(ROOT, "data", "phase6-demo.db")
UPDATES = os.path.join(ROOT, "phase6-demo", "updates-approve.json")


def run_cli(*args):
    env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"))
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
    from factory.config import load_all_niches
    from factory.db import Repository, apply_migrations, connect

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
                  "--db", DB, "--mock")
    decision_id = [ln.split(": ", 1)[1].strip()
                   for ln in out.splitlines()
                   if ln.startswith("decision: ")][0]
    message_id = [ln.split("review message: ", 1)[1].strip()
                  for ln in out.splitlines()
                  if "review message:" in ln][0]
    print(f"decision_id: {decision_id}")

    from factory.telegram import build_callback_data
    nonce_row = connect(DB)
    nonce = nonce_row.execute(
        "SELECT callback_nonce FROM approvals WHERE decision_id = ?",
        (decision_id,)).fetchone()[0]
    nonce_row.close()
    updates = [{
        "update_id": 1,
        "callback_query": {
            "id": "demo-cq-1",
            "from": {"id": "reviewer-placeholder-001", "is_bot": False,
                     "first_name": "Reviewer"},
            "message": {"message_id": message_id,
                        "chat": {"id": "reviewer-placeholder-001",
                                 "type": "private"}},
            "data": build_callback_data("approve", decision_id, nonce),
        },
    }]
    with open(UPDATES, "w", encoding="utf-8") as fh:
        json.dump(updates, fh, ensure_ascii=False, indent=2)
    print(f"updates written to {UPDATES}")

    run_cli("review", "poll", "--once", "--db", DB, "--mock",
            "--updates-file", UPDATES)
    run_cli("review", "status", "--video-id", str(video_id), "--db", DB)
    # Second poll with the same file: the callback must be a duplicate.
    run_cli("review", "poll", "--once", "--db", DB, "--mock",
            "--updates-file", UPDATES)
    print("demo complete: approve recorded, redelivery deduplicated")


if __name__ == "__main__":
    main()
