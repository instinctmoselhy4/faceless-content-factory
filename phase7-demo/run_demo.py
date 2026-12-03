#!/usr/bin/env python3
"""Phase 7 demo: mock Instagram publish over the Phase 5 video.

Registers output/produce-general-3.mp4 (the verified Phase 5 demo video)
as a video row, approves it with the placeholder reviewer, then runs the
real CLI end to end with --mock:
  publish --mock -> publish status -> publish again (idempotent replay)
No network, no token, no real Instagram contact, no hosting account.
The public URL base is the non-routable example.invalid placeholder —
the mock client never fetches it. The demo DB lives in data/
(git-ignored); the transcript below is the recorded evidence.
Run from the project root: python3 phase7-demo/run_demo.py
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
DB = os.path.join(ROOT, "data", "phase7-demo.db")
TRANSCRIPT = os.path.join(ROOT, "phase7-demo", "transcript.txt")
VIDEO_URL_BASE = "https://example.invalid/videos"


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
    from factory.approval import DEFAULT_ALLOWLIST, create_approval, decide_approval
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
    decision_id = "77777777-8888-9999-aaaa-bbbbbbbbbbbb"
    create_approval(repo, video_id, decision_id, "deadbeef",
                    1, 1, sha)
    decide_approval(repo, decision_id, DEFAULT_ALLOWLIST[0], "approved")
    conn.close()
    print(f"video {video_id} registered, sha256 {sha[:16]}…, approved")

    transcript = []
    out = run_cli("publish", "--video-id", str(video_id),
                  "--db", DB, "--mock", "--video-url-base", VIDEO_URL_BASE)
    transcript.append("$ factory publish --video-id 1 --mock\n" + out)
    out = run_cli("publish", "status", "--video-id", str(video_id),
                  "--db", DB)
    transcript.append("$ factory publish status --video-id 1\n" + out)
    # Second publish: the stored outcome, no second API call.
    out = run_cli("publish", "--video-id", str(video_id),
                  "--db", DB, "--mock", "--video-url-base", VIDEO_URL_BASE)
    transcript.append("$ factory publish --video-id 1 --mock (again)\n" + out)
    with open(TRANSCRIPT, "w", encoding="utf-8") as fh:
        fh.write("Phase 7 demo — mock Instagram publish\n")
        fh.write(f"video {video_id}, sha256 {sha}\n")
        fh.write(f"public url base: {VIDEO_URL_BASE} (placeholder, never fetched)\n\n")
        fh.write("\n".join(transcript))
    print("demo complete: published (mock), status shown, replay idempotent")


if __name__ == "__main__":
    main()
