"""Phase 4 tests: templates, ASS, voice rotation, ducking, render, QC, produce."""
import dataclasses
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from factory.ass import build_ass, wrap_cue  # noqa: E402
from factory.produce import produce_video  # noqa: E402
from factory.qc import run_qc  # noqa: E402
from factory.render import (  # noqa: E402
    duck_music, make_placeholder_footage, mean_volume_db, probe, render_video)
from factory.templates import load_template  # noqa: E402
from factory.voice import (  # noqa: E402
    estimate_duration_seconds, pick_voice, placeholder_music, placeholder_tts)

ROOT = os.path.join(os.path.dirname(__file__), "..")
CONFIG = os.path.join(ROOT, "config")
GENERAL_TEMPLATE = os.path.join(CONFIG, "templates", "general.yaml")


def _ffprobe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


# -- templates -------------------------------------------------------------
def test_template_loads_and_is_safe():
    tpl = load_template(GENERAL_TEMPLATE)
    assert tpl.name == "general"
    assert tpl.font == "Noto Sans Arabic"
    assert tpl.subtitle_block_bottom_y() == 1920 - 700
    assert tpl.subtitle_block_bottom_y() <= 1248
    assert tpl.subtitle_block_top_y(2) >= 269


def test_template_rejects_unsafe_margin(tmp_path):
    bad = tmp_path / "bad.yaml"
    tpl = load_template(GENERAL_TEMPLATE)
    data = dataclasses.asdict(tpl)
    data["margin_v"] = 180  # Phase 1 position, inside the UI zone
    import yaml
    bad.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError, match="margin_v"):
        load_template(str(bad))


# -- ASS -------------------------------------------------------------------
def test_build_ass_two_cues():
    tpl = load_template(GENERAL_TEMPLATE)
    cues = [(0.0, 4.0, "هذا اختبار أول"), (4.0, 9.5, "وهذا اختبار ثانٍ أطول قليلًا")]
    ass = build_ass(cues, tpl)
    assert ass.count("Dialogue:") == 2
    assert "Noto Sans Arabic" in ass
    assert "MarginV" in ass
    assert "0:00:00.00" in ass and "0:00:09.50" in ass


def test_wrap_cue_limits_lines_and_words():
    text = " ".join(f"كلمة{i}" for i in range(30))
    lines = wrap_cue(text, max_words=12, max_lines=2)
    assert len(lines) == 2
    assert len(lines[0].split()) == 12
    assert " ".join(lines) == text


def test_build_ass_rejects_empty():
    tpl = load_template(GENERAL_TEMPLATE)
    with pytest.raises(ValueError):
        build_ass([], tpl)


# -- voice -----------------------------------------------------------------
def test_pick_voice_rotates():
    voices = ["a", "b", "c"]
    assert [pick_voice(voices, i) for i in range(6)] == ["a", "b", "c", "a", "b", "c"]


def test_estimate_duration():
    assert estimate_duration_seconds(" ".join(["x"] * 27)) == pytest.approx(10.0)
    assert estimate_duration_seconds("كلمة واحدة") >= 1.5


def test_placeholder_tts_duration(tmp_path):
    out = str(tmp_path / "voice.m4a")
    dur = placeholder_tts(" ".join(["كلمة"] * 8), out)
    assert dur == pytest.approx(8 / 2.7, abs=0.05)
    assert abs(_ffprobe_duration(out) - dur) < 0.4


# -- ducking ---------------------------------------------------------------
def test_ducking_lowers_music(tmp_path):
    music = str(tmp_path / "music.m4a")
    voice = str(tmp_path / "voice.m4a")
    ducked = str(tmp_path / "ducked.m4a")
    placeholder_music(6.0, music, volume=0.5)
    placeholder_tts(" ".join(["كلمة"] * 16), voice)
    duck_music(music, voice, ducked, threshold_db=-30, ratio=8)
    assert mean_volume_db(ducked) < mean_volume_db(music) - 3


# -- render + QC -----------------------------------------------------------
def _short_template():
    tpl = load_template(GENERAL_TEMPLATE)
    return dataclasses.replace(tpl, min_duration_seconds=5,
                               max_duration_seconds=60)


def test_render_and_qc_pass(tmp_path):
    tpl = _short_template()
    voice = str(tmp_path / "voice.m4a")
    music = str(tmp_path / "music.m4a")
    ass = str(tmp_path / "subs.ass")
    out = str(tmp_path / "out.mp4")
    text = " ".join(["كلمة"] * 16)  # ~5.9 s
    placeholder_tts(text, voice)
    placeholder_music(6.0, music)
    with open(ass, "w", encoding="utf-8") as fh:
        fh.write(build_ass([(0.0, 6.0, text)], tpl))
    result = render_video(None, voice, music, ass, out, tpl, 6.0)
    assert result["size_bytes"] > 100_000
    info = probe(out)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1080, 1920)
    checks = run_qc(out, tpl, expected_cues=1)
    failed = [c for c in checks if not c.passed]
    assert not failed, [repr(c) for c in checks]


def test_qc_rejects_wrong_resolution(tmp_path):
    tpl = _short_template()
    bad = str(tmp_path / "bad.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "testsrc2=size=540x960:rate=30:duration=6",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
         "-ar", "48000", "-shortest", bad],
        check=True)
    checks = run_qc(bad, tpl, expected_cues=1)
    res = next(c for c in checks if c.name == "resolution")
    assert not res.passed


# -- produce end to end ----------------------------------------------------
def test_produce_end_to_end(tmp_path):
    # Temp config dir with a relaxed min duration for a short test video.
    import shutil
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    tpl = load_template(str(cfg / "templates" / "general.yaml"))
    import yaml
    data = dataclasses.asdict(tpl)
    data["min_duration_seconds"] = 5
    (cfg / "templates" / "general.yaml").write_text(
        yaml.safe_dump(data), encoding="utf-8")
    db = str(tmp_path / "factory.db")
    out_dir = str(tmp_path / "output")
    lines = [" ".join(["كلمة"] * 12), " ".join(["كلمة"] * 12)]
    result = produce_video(db, "general", str(cfg), "موضوع اختبار",
                           script_lines=lines, out_dir=out_dir)
    assert result["qc_passed"], result["qc"]
    assert os.path.exists(result["path"])
    assert result["voice"] == "mock-voice-ar-eg-1"  # first video -> first voice
    from factory.db import Repository, connect
    conn = connect(db)
    repo = Repository(conn)
    video = repo.get_video(result["video_id"])
    assert video["status"] == "ready-for-review"
    conn.close()
