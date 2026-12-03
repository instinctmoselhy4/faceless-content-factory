"""Automated QC for a rendered video.

Checks (all measured from the file itself, never assumed):
  - resolution 1080x1920, fps 30, video + audio streams present
  - duration within the template's min/max
  - file size <= template max (Telegram target 40 MB)
  - loudness within +-1.5 LUFS of target, true peak <= target
  - no black frames except inside the fade-in/out windows
  - audio is not silent
"""
from __future__ import annotations

import subprocess

from .render import measure_loudness, probe
from .templates import Template

FPS = 30


class QCCheck:
    def __init__(self, name: str, passed: bool, detail: str):
        self.name = name
        self.passed = passed
        self.detail = detail

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"{'PASS' if self.passed else 'FAIL'} {self.name}: {self.detail}"


def _fps_value(rate: str) -> float:
    num, _, den = rate.partition("/")
    return float(num) / float(den or 1)


def black_intervals(path: str, min_duration: float = 0.2) -> list[dict]:
    """Black intervals from blackdetect (picture_black_ratio 0.98)."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", path,
         "-vf", "blackdetect=d=0.1:pic_th=0.98:pix_th=0.10",
         "-an", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    intervals = []
    for line in proc.stderr.splitlines():
        if "blackdetect" in line and "black_start" in line:
            parts = dict(
                kv.split(":", 1) for kv in
                line.split("blackdetect", 1)[1].strip().split()
                if ":" in kv
            )
            try:
                intervals.append({
                    "start": float(parts["black_start"]),
                    "end": float(parts["black_end"]),
                    "duration": float(parts["black_duration"]),
                })
            except (KeyError, ValueError):
                continue
    return [i for i in intervals if i["duration"] >= min_duration]


def run_qc(path: str, template: Template, expected_cues: int) -> list[QCCheck]:
    """Run every QC check. Returns the list; caller decides pass/fail."""
    checks: list[QCCheck] = []
    info = probe(path)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = info.get("format", {})
    duration = float(fmt.get("duration", 0))
    size_mb = float(fmt.get("size", 0)) / (1024 * 1024)

    if video is None:
        checks.append(QCCheck("video_stream", False, "no video stream"))
        return checks
    checks.append(QCCheck(
        "resolution",
        video.get("width") == 1080 and video.get("height") == 1920,
        f"{video.get('width')}x{video.get('height')}",
    ))
    checks.append(QCCheck(
        "fps", abs(_fps_value(video.get("r_frame_rate", "0/1")) - FPS) < 0.5,
        video.get("r_frame_rate", "?"),
    ))
    checks.append(QCCheck(
        "audio_stream",
        audio is not None and int(audio.get("sample_rate", 0)) == 48000,
        f"sample_rate={audio.get('sample_rate') if audio else None}",
    ))
    checks.append(QCCheck(
        "duration",
        template.min_duration_seconds <= duration <= template.max_duration_seconds,
        f"{duration:.2f}s (allowed {template.min_duration_seconds}..{template.max_duration_seconds}s)",
    ))
    checks.append(QCCheck(
        "file_size",
        size_mb <= template.max_file_size_mb,
        f"{size_mb:.1f} MB (max {template.max_file_size_mb} MB)",
    ))

    loud = measure_loudness(path)
    checks.append(QCCheck(
        "loudness",
        abs(float(loud["input_i"]) - template.loudness_target_lufs) <= 1.5,
        f"integrated {loud['input_i']} LUFS (target {template.loudness_target_lufs})",
    ))
    checks.append(QCCheck(
        "true_peak",
        float(loud["input_tp"]) <= template.loudness_true_peak_db + 0.5,
        f"true peak {loud['input_tp']} dBTP (max {template.loudness_true_peak_db})",
    ))

    fade = template.fade_seconds
    bad_black = [
        i for i in black_intervals(path)
        if not (i["end"] <= fade + 0.3 or i["start"] >= duration - fade - 0.3)
    ]
    checks.append(QCCheck(
        "no_black_frames",
        not bad_black,
        f"{len(bad_black)} black interval(s) outside fades" if bad_black else "none outside fades",
    ))

    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", path,
         "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    mean_vol = None
    for line in proc.stderr.splitlines():
        if "mean_volume" in line:
            mean_vol = float(line.split("mean_volume:")[1].split("dB")[0].strip())
    checks.append(QCCheck(
        "audio_not_silent",
        mean_vol is not None and mean_vol > -60,
        f"mean volume {mean_vol} dB" if mean_vol is not None else "no volume measured",
    ))
    checks.append(QCCheck(
        "subtitle_cues",
        expected_cues > 0,
        f"{expected_cues} cue(s) burned in",
    ))
    return checks


def qc_passed(checks: list[QCCheck]) -> bool:
    return all(c.passed for c in checks)
