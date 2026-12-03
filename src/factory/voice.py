"""Voice selection and placeholder TTS.

Real TTS providers plug in later through the TTSProvider interface
(Phase 3). Until a provider is connected, the placeholder synthesises a
tone whose duration matches the script at a realistic Arabic speaking
rate, so the render pipeline, timings and ducking can be tested end to
end with no account, key or network.
"""
from __future__ import annotations

import subprocess

# Words per second for Arabic voiceover; 2.7 is a realistic mid-range
# estimate for clear, paced narration.
WORDS_PER_SECOND = 2.7
MIN_CUE_SECONDS = 1.5


def pick_voice(voices: list[str], video_index: int) -> str:
    """Deterministic round-robin voice rotation by produced-video count."""
    if not voices:
        raise ValueError("no voices configured for this niche")
    return voices[video_index % len(voices)]


def estimate_duration_seconds(text: str) -> float:
    """Duration of spoken `text` at WORDS_PER_SECOND, with a floor."""
    words = len(text.split())
    return max(MIN_CUE_SECONDS, words / WORDS_PER_SECOND)


def script_timings(cues_text: list[str]) -> list[tuple[float, float, str]]:
    """Sequential (start, end, text) timings for a list of cue texts."""
    timed: list[tuple[float, float, str]] = []
    t = 0.0
    for text in cues_text:
        dur = estimate_duration_seconds(text)
        timed.append((t, t + dur, text))
        t += dur
    return timed


def placeholder_tts(text: str, out_path: str, frequency: int = 440) -> float:
    """Synthesise a placeholder voice track (sine tone) for `text`.

    Returns the track duration in seconds. The tone is a stand-in for a
    real voiceover: same duration, same sample rate, mono 48 kHz.
    """
    duration = estimate_duration_seconds(text)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i",
        f"sine=frequency={frequency}:sample_rate=48000:duration={duration:.3f}",
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "1",
        out_path,
    ]
    subprocess.run(cmd, check=True)
    return duration


def placeholder_music(duration: float, out_path: str, volume: float = 0.15) -> None:
    """Synthesise placeholder background music (low two-tone pad)."""
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i",
        f"sine=frequency=220:sample_rate=48000:duration={duration:.3f}",
        "-f", "lavfi", "-i",
        f"sine=frequency=330:sample_rate=48000:duration={duration:.3f}",
        "-filter_complex",
        f"[0:a][1:a]amix=inputs=2:duration=first,volume={volume}[a]",
        "-map", "[a]", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
        out_path,
    ]
    subprocess.run(cmd, check=True)
