"""Real FFmpeg rendering: footage + voice + ducked music + burned subtitles.

Pipeline (all local, no network):
  footage (local file, or generated moving test pattern)
    -> scale/crop to 1080x1920, optional Ken Burns zoompan, fade in/out
    -> burn ASS subtitles (libass)
  voice + music -> sidechaincompress ducks the music under the voice
    -> mix -> afade -> loudnorm to the template target
  encode H.264 + AAC 48 kHz, 30 fps, yuv420p.
"""
from __future__ import annotations

import json
import os
import subprocess

from .templates import Template

FRAME_W = 1080
FRAME_H = 1920
FPS = 30


class RenderError(Exception):
    pass


def _db_to_linear(db: float) -> float:
    """sidechaincompress takes a linear 0..1 threshold, not dB."""
    return 10 ** (db / 20.0)


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RenderError(f"ffmpeg failed: {' '.join(cmd)}\n{proc.stderr[-2000:]}")


def make_placeholder_footage(duration: float, out_path: str) -> None:
    """Generate moving test footage (placeholder for real stock)."""
    _run([
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i",
        f"testsrc2=size=1280x720:rate={FPS}:duration={duration:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        out_path,
    ])


def render_video(
    footage_path: str | None,
    voice_path: str,
    music_path: str,
    ass_path: str,
    out_path: str,
    template: Template,
    duration: float,
) -> dict:
    """Render the final video. Returns {path, duration, size_bytes}."""
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    fade = template.fade_seconds
    if template.ken_burns:
        zoom = (
            f"zoompan=z='min(zoom+{0.0005 * (template.ken_burns_max_zoom - 1) / 0.15:.6f},"
            f"{template.ken_burns_max_zoom})':d=1:s={FRAME_W}x{FRAME_H}:fps={FPS}"
        )
        video_chain = (
            f"scale={FRAME_W}:{FRAME_H}:force_original_aspect_ratio=increase,"
            f"crop={FRAME_W}:{FRAME_H},{zoom}"
        )
    else:
        video_chain = (
            f"scale={FRAME_W}:{FRAME_H}:force_original_aspect_ratio=increase,"
            f"crop={FRAME_W}:{FRAME_H}"
        )
    video_chain += (
        f",fade=t=in:st=0:d={fade},fade=t=out:st={max(0.0, duration - fade):.3f}:d={fade},"
        f"ass={_escape_filter_arg(ass_path)}"
    )
    audio_chain = (
        f"[1:a]aresample=48000,asplit=2[voice_sc][voice_mix];"
        f"[2:a]aresample=48000,volume={template.music_volume}[music];"
        f"[music][voice_sc]sidechaincompress=threshold={_db_to_linear(template.duck_threshold_db)}:"
        f"ratio={template.duck_ratio}:attack=200:release=500[ducked];"
        f"[voice_mix][ducked]amix=inputs=2:duration=first:normalize=0,"
        f"afade=t=in:st=0:d={fade},afade=t=out:st={max(0.0, duration - fade):.3f}:d={fade},"
        f"loudnorm=I={template.loudness_target_lufs}:TP={template.loudness_true_peak_db}:LRA=11[aout]"
    )
    if footage_path is None:
        inputs = [
            "-f", "lavfi", "-i",
            f"testsrc2=size=1280x720:rate={FPS}:duration={duration:.3f}",
        ]
        video_input_index = "0"
    else:
        inputs = ["-i", footage_path]
        video_input_index = "0"
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        *inputs,
        "-i", voice_path,
        "-i", music_path,
        "-filter_complex",
        f"[{video_input_index}:v]{video_chain}[v];{audio_chain}",
        "-map", "[v]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
        "-t", f"{duration:.3f}",
        out_path,
    ]
    _run(cmd)
    return {
        "path": out_path,
        "duration": duration,
        "size_bytes": os.path.getsize(out_path),
    }


def _escape_filter_arg(path: str) -> str:
    # FFmpeg filter args: escape ':' and '\'' in the path.
    return path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def probe(path: str) -> dict:
    """ffprobe: streams, resolution, fps, duration, size."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate",
         "-show_entries", "format=duration,size",
         "-of", "json", path],
        capture_output=True, text=True, check=True,
    )
    return json.loads(proc.stdout)


def measure_loudness(path: str) -> dict:
    """Measure integrated loudness and true peak with loudnorm (JSON)."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", path,
         "-af", "loudnorm=print_format=json", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    text = proc.stderr
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        raise RenderError(f"could not parse loudnorm output: {text[-1000:]}")
    return json.loads(text[start:end + 1])


def mean_volume_db(path: str) -> float:
    """Mean volume (dB) of an audio file via volumedetect."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", path,
         "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    for line in proc.stderr.splitlines():
        if "mean_volume" in line:
            return float(line.split("mean_volume:")[1].split("dB")[0].strip())
    raise RenderError(f"volumedetect gave no mean_volume: {proc.stderr[-1000:]}")


def duck_music(music_path: str, voice_path: str, out_path: str,
               threshold_db: float, ratio: float) -> None:
    """Render ONLY the ducked music stream (for testing the ducking)."""
    _run([
        "ffmpeg", "-y", "-v", "error",
        "-i", music_path, "-i", voice_path,
        "-filter_complex",
        f"[0:a]aresample=48000[music];[1:a]aresample=48000[voice];"
        f"[music][voice]sidechaincompress=threshold={_db_to_linear(threshold_db)}:"
        f"ratio={ratio}:attack=200:release=500[out]",
        "-map", "[out]", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
        out_path,
    ])
