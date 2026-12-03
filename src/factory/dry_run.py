"""Mock dry run — full pipeline with MOCKS only. No network, no video.

Stages: idea -> research -> script -> fact-check (mock) -> voice (mock)
-> stock (mock) -> render (mock: placeholder record + sha256, NOT a real
video) -> qc (mock) -> ready-for-review.

The run id is deterministic per niche, so killing the process mid-run and
running again resumes from the last checkpoint with no duplicates:
succeeded stages are skipped, a stage left 'running' by a crash is
re-claimed, and every DB insert is guarded by a UNIQUE constraint.
"""

from __future__ import annotations

import hashlib
import os
import time

from . import jobs
from .config import load_all_niches
from .db import Repository, apply_migrations, connect
from .mocks import MockLLM, MockMusic, MockStock, MockTTS

STAGES = [
    "idea",
    "research",
    "script",
    "fact-check",
    "voice",
    "stock",
    "render",
    "qc",
    "ready-for-review",
]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_dry_run(db_path: str, niche_slug: str, config_dir: str,
                slow: bool = False) -> dict:
    niches = load_all_niches(os.path.join(config_dir, "niches"))
    if niche_slug not in niches:
        raise ValueError(f"unknown niche: {niche_slug}")
    niche = niches[niche_slug]
    if not niche.enabled:
        raise ValueError(f"niche '{niche_slug}' is disabled")

    conn = connect(db_path)
    try:
        apply_migrations(conn)
        repo = Repository(conn)
        niche_id = repo.upsert_niche(niche)

        run_id = f"dryrun-{niche_slug}-001"
        topic = f"{niche_slug}-mock-topic-001"
        topic_hash = _sha(topic)
        llm, tts, stock, music = MockLLM(), MockTTS(), MockStock(), MockMusic()

        video_sha = _sha(f"{run_id}:{topic}")
        # Recover the video id so a resumed run (after a kill) can continue.
        video_id = repo.get_video_by_sha(video_sha)
        crash_after = os.environ.get("FACTORY_CRASH_AFTER")

        for stage in STAGES:
            job_key = f"{run_id}:{stage}"
            row, already_done = jobs.claim_job(repo, job_key, stage)
            if already_done:
                continue
            if row["state"] != "running":
                # Blocked state (needs_review / cancelled): stop here.
                break
            try:
                if stage == "idea":
                    if repo.topic_used(topic_hash):
                        pass  # exact duplicate topic: reuse, do not re-add
                    else:
                        repo.add_idea(niche_id, topic, topic_hash)
                        repo.mark_topic_used(topic_hash)
                elif stage == "research":
                    # Mock research: look the source up, but do NOT store it
                    # yet — sources are attached to the video once it exists
                    # (see the script stage below), so no source row ever
                    # carries a NULL video_id.
                    llm.generate(f"research:{topic}")
                elif stage == "script":
                    video_id = repo.create_video(
                        niche_id, f"Mock video: {topic}", video_sha,
                        template=niche.template_set, voice=niche.voices[0])
                    if not repo.source_exists("https://example.invalid/source"):
                        repo.add_source(video_id, "mock",
                                        "https://example.invalid/source",
                                        reference_text="mock source")
                    repo.add_script(video_id, 1, llm.generate(topic),
                                    model="mock-llm", verification_status="mock")
                elif stage == "fact-check":
                    # Mock verification: the mock script always matches itself.
                    if not repo.quota_exists("mock-llm", "calls"):
                        repo.add_quota_usage("mock-llm", "calls", 1)
                elif stage == "voice":
                    audio = tts.synthesize(f"Mock voiceover for {topic}",
                                           niche.voices[0])
                    if not repo.asset_exists(video_id, "audio"):
                        repo.add_asset(video_id, "audio", "mock-tts",
                                       sha256=_sha(audio.decode("latin-1")))
                elif stage == "stock":
                    clip = stock.search(topic)[0]
                    track = music.search("calm")[0]
                    if not repo.asset_exists(video_id, "video"):
                        repo.add_asset(video_id, "video", clip["provider"],
                                       provider_url=clip["url"],
                                       licence=clip["licence"])
                    if not repo.asset_exists(video_id, "music"):
                        repo.add_asset(video_id, "music", track["provider"],
                                       provider_url=track["url"],
                                       licence=track["licence"])
                elif stage == "render":
                    # MOCK render: placeholder record + sha256 only. No video.
                    repo.set_video_status(video_id, "rendered-mock")
                elif stage == "qc":
                    if repo.get_video(video_id) is None:
                        raise RuntimeError("mock QC failed: no video record")
                elif stage == "ready-for-review":
                    repo.add_caption(video_id, 1, f"Mock caption: {topic}",
                                     hashtags=",".join(niche.hashtags))
                    repo.set_video_status(video_id, "ready-for-review")
                    repo.mark_topic_used(topic_hash, video_id)
                if slow:
                    time.sleep(0.5)
                jobs.complete_job(repo, job_key)
            except Exception as exc:  # noqa: BLE001 — record and re-raise
                repo.add_error(stage, str(exc))
                jobs.fail_job(repo, job_key, str(exc))
                raise
            if crash_after == stage:
                # Simulate a kill: exit immediately with no cleanup.
                os._exit(3)

        states = {
            row["job_key"]: row["state"]
            for row in repo.list_jobs(run_id)
        }
        return {"run_id": run_id, "niche": niche_slug, "video_sha256": video_sha,
                "stages": states}
    finally:
        conn.close()
