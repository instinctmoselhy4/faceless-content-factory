"""Produce a real video: script -> voice -> render -> QC -> record.

All inputs are local in this phase (placeholder voice/music/footage);
real providers plug into the same steps through the Phase 3 interfaces.
The produced video is recorded in the database with status
`ready-for-review` (QC passed) or `needs_review` (QC failed) — never
published by this command.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile

from .ass import build_ass
from .config import load_account, load_niche
from .db import Repository, apply_migrations, connect
from .jobs import claim_job, complete_job, fail_job
from .qc import qc_passed, run_qc
from .render import make_placeholder_footage, render_video
from .templates import load_template
from .verify import VerificationReport, verify_claims
from .voice import pick_voice, placeholder_music, placeholder_tts, script_timings


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _mock_script_lines(topic: str) -> list[str]:
    """Deterministic mock script (placeholder for the LLM script stage)."""
    return [
        f"هل تعلم أن {topic} من أكثر المواضيع التي يبحث عنها الناس؟",
        "في هذا الفيديو نشرح الفكرة ببساطة، خطوة بخطوة، وبدون تعقيد.",
        "النقطة الأولى: الفهم الصحيح يبدأ من السؤال الصحيح، وليس من الإجابة.",
        "النقطة الثانية: التطبيق اليومي الصغير أفضل من الحماس المؤقت.",
        "الخلاصة: ابدأ الآن، ولو بخطوة واحدة صغيرة كل يوم.",
    ]


def produce_video(db_path: str, niche_slug: str, config_dir: str,
                  topic: str, script_lines: list[str] | None = None,
                  footage_path: str | None = None,
                  out_dir: str | None = None,
                  claims_file: str | None = None,
                  allow_network: bool = True,
                  cross_check_quran: bool = False) -> dict:
    """Run the full produce pipeline. Returns a summary dict."""
    niche = load_niche(os.path.join(config_dir, "niches", f"{niche_slug}.yaml"))
    if not niche.enabled:
        raise ValueError(f"niche {niche_slug} is disabled")
    template = load_template(
        os.path.join(config_dir, "templates", f"{niche_slug}.yaml"))
    account = load_account(
        os.path.join(config_dir, "accounts", f"{niche_slug}_instagram.yaml"),
        {niche_slug})

    lines = script_lines or _mock_script_lines(topic)
    cues = script_timings(lines)
    duration = cues[-1][1]
    if duration > template.max_duration_seconds:
        raise ValueError(
            f"script duration {duration:.1f}s exceeds template max "
            f"{template.max_duration_seconds}s; shorten the script")
    if duration < template.min_duration_seconds:
        raise ValueError(
            f"script duration {duration:.1f}s below template min "
            f"{template.min_duration_seconds}s; lengthen the script")

    conn = connect(db_path)
    apply_migrations(conn)
    repo = Repository(conn)
    niche_id = repo.upsert_niche(niche)
    repo.upsert_account(account, niche_id)
    video_index = repo.count("videos")
    voice = pick_voice(niche.voices, video_index)
    run_key = f"produce-{niche_slug}-{video_index + 1}"
    out_dir = out_dir or os.path.join(
        os.path.dirname(db_path), "..", "output")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.abspath(os.path.join(out_dir, f"{run_key}.mp4"))

    workdir = tempfile.mkdtemp(prefix="factory-produce-")
    try:
        job_kinds = ["voice", "render", "qc"]
        if claims_file:
            job_kinds.insert(0, "fact-check")
        jobs = {}
        for kind in job_kinds:
            key = f"{run_key}:{kind}"
            jobs[kind] = key
            claim_job(repo, key, kind)

        # -- fact-check (content verification) ---------------------------
        verification = None
        if claims_file:
            with open(claims_file, encoding="utf-8") as fh:
                claims = json.load(fh)
            project_root = os.path.dirname(os.path.abspath(config_dir))
            verification = verify_claims(
                claims,
                pinned_quran_path=os.path.join(
                    project_root, "sources", "quran-uthmani.txt"),
                hadith_cache_dir=os.path.join(
                    project_root, "sources", "hadith"),
                allow_network=allow_network,
                cross_check_quran=cross_check_quran)
            report_path = os.path.join(out_dir, f"{run_key}-verification.json")
            with open(report_path, "w", encoding="utf-8") as fh:
                json.dump(verification.to_dict(), fh, ensure_ascii=False, indent=2)
            complete_job(repo, jobs["fact-check"])

        # -- voice (placeholder TTS) --------------------------------------
        voice_path = os.path.join(workdir, "voice.m4a")
        full_text = " ".join(lines)
        placeholder_tts(full_text, voice_path)
        complete_job(repo, jobs["voice"])

        # -- music (placeholder) ------------------------------------------
        music_path = os.path.join(workdir, "music.m4a")
        placeholder_music(duration, music_path,
                          volume=template.music_volume)

        # -- footage (local file, or placeholder test pattern) ------------
        local_footage = footage_path
        if local_footage is None:
            local_footage = os.path.join(workdir, "footage.mp4")
            make_placeholder_footage(duration, local_footage)

        # -- subtitles ----------------------------------------------------
        ass_path = os.path.join(workdir, "subs.ass")
        with open(ass_path, "w", encoding="utf-8") as fh:
            fh.write(build_ass(cues, template))

        # -- render -------------------------------------------------------
        result = render_video(local_footage, voice_path, music_path,
                              ass_path, out_path, template, duration)
        complete_job(repo, jobs["render"])

        # -- QC -----------------------------------------------------------
        checks = run_qc(out_path, template, expected_cues=len(cues))
        passed = qc_passed(checks)
        complete_job(repo, jobs["qc"])

        # -- record -------------------------------------------------------
        sha = _sha256_file(out_path)
        title = lines[0][:80]
        verified_ok = verification is None or verification.all_verified
        status = ("ready-for-review" if (passed and verified_ok)
                  else "needs_review")
        verification_status = ("mock" if verification is None else
                               "verified" if verification.all_verified else "failed")
        video_id = repo.create_video(
            niche_id, title, sha,
            status=status,
            template=template.name, voice=voice)
        repo.add_idea(niche_id, topic, hashlib.sha256(topic.encode()).hexdigest())
        repo.mark_topic_used(hashlib.sha256(topic.encode()).hexdigest(), video_id)
        repo.add_script(video_id, 1, full_text, model="mock",
                        verification_status=verification_status)
        repo.add_caption(video_id, 1, title,
                         hashtags=" ".join(niche.hashtags))
        repo.add_asset(video_id, "video", "local", local_path=out_path,
                       sha256=sha)
        repo.add_asset(video_id, "voice", "placeholder-tts",
                       local_path=voice_path)
        repo.add_asset(video_id, "music", "placeholder",
                       local_path=music_path)
        if verification is not None:
            for vr in verification.results:
                if vr.status == "verified":
                    repo.add_source(
                        video_id, vr.claim.get("kind", "general"),
                        vr.source, data_date=vr.data_date or None,
                        reference_text=(vr.retrieved or "")[:500])
        return {
            "run_key": run_key,
            "path": out_path,
            "sha256": sha,
            "duration": duration,
            "size_bytes": result["size_bytes"],
            "voice": voice,
            "video_id": video_id,
            "qc_passed": passed,
            "qc": [{"name": c.name, "passed": c.passed, "detail": c.detail}
                   for c in checks],
            "verification": (verification.to_dict()
                             if verification is not None else None),
            "status": status,
        }
    except Exception as exc:
        for kind, key in jobs.items():
            try:
                fail_job(repo, key, str(exc))
            except Exception:
                pass
        raise
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        conn.close()
