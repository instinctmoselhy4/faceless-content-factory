# Phase 4 — Production Engine Report
**Date:** 2026-12-03 · **Status:** COMPLETE, awaiting review · **Scope:** real local rendering engine; all inputs are local placeholders (no accounts, keys, or network). Real TTS/stock providers plug into the same steps later through the Phase 3 interfaces.

## What was built
- `config/templates/{general,religious,economic}.yaml` — per-niche render templates (font, size, margins, Ken Burns, fades, ducking, loudness, duration/size limits). Validated by `src/factory/templates.py`, which **rejects any template whose subtitle block would fall below y=1248** (Phase 3.5 safe-zone rule: MarginV ≥ 672) or above y=269.
- `src/factory/ass.py` — ASS generation from timed cues: wraps to ≤2 lines × ≤12 words, keeps cue timings, uses the template's font/margins.
- `src/factory/voice.py` — deterministic round-robin voice rotation by produced-video count; placeholder TTS (sine tone, loudnorm'd to -16 LUFS) whose duration matches the script at 2.7 words/second; placeholder music (low two-tone pad).
- `src/factory/render.py` — FFmpeg render: scale/crop 1080×1920, Ken Burns zoompan (max zoom 1.15), fade in/out 0.5 s, ASS burn-in, voice + music through `sidechaincompress` ducking, `loudnorm` to the template target, H.264 + AAC 48 kHz, 30 fps.
- `src/factory/qc.py` — 10 automated checks measured from the file: resolution, fps, audio stream 48 kHz, duration, file size ≤40 MB, loudness ±1.5 LUFS, true peak, no black frames outside fades, audio not silent, subtitle cue count.
- `src/factory/produce.py` + CLI `produce` — full pipeline (voice → render → QC → DB record). Status is `ready-for-review` on QC pass, `needs_review` on failure. Never publishes.
- `tests/test_phase4.py` — 12 new tests.

## Acceptance evidence
- **Tests: 54 passed, 0 failed** (`PYTHONPATH=src python3 -m pytest tests/`, 31.8 s) — 42 Phase 3 + 12 Phase 4.
- **Demo video (real render):** `output/produce-general-1.mp4` — 35.9 s, 1080×1920, 30 fps, 8.2 MB, voice `mock-voice-ar-eg-1`, sha256 `4a164451d83927cf14ea184a15991dc298c487d7fd1dce14a199f926b007af8b`. Script: `phase4-demo/script_dreams.txt` (6 cues, topic "لماذا ننسى الأحلام"). Render time 58.7 s wall (~1.6× realtime, Ken Burns is the main cost).
- **QC: 10/10 PASS** — resolution 1080×1920, fps 30/1, audio 48 kHz, duration 35.93 s (30–60), size 8.2 MB (≤40), loudness **-15.98 LUFS** (target -16), true peak -11.49 dBTP (low only because the placeholder tone is quiet), no black frames outside fades, mean volume -15.3 dB, 6 cues burned in.
- **Frames inspected visually** (`phase4-demo/frame_3s.png`, `frame_20s.png`): 2-line wrapping correct, punctuation in place, subtitles inside the safe band, Ken Burns zoom visibly progressing between frames.
- **DB record:** video id 1, status `ready-for-review`, template `general`, 1 script, 1 caption, 3 assets, 3 jobs (voice/render/qc, all succeeded).

## Bugs found and fixed during the phase (all verified by tests)
1. `sidechaincompress` threshold is **linear 0..1, not dB** — threshold -20 was rejected as out of range. Fixed by converting dB→linear (`10^(dB/20)`).
2. The FFmpeg `sine` source is quiet (mean -21.1 dB), so a -20 dB ducking threshold barely triggered (1 dB reduction). Fixed two ways: placeholder voice is now loudnorm'd to -16 LUFS (real-voice level), and the ducking threshold is **-30 dB** in all templates (measured ducking now clearly exceeds 3 dB).
3. A filter output label used twice (`[voice]` as both sidechain and mix input) fails graph binding — fixed with `asplit=2`.
4. `produce` passed a list to `add_caption(..., hashtags=...)`, which expects a string — fixed to space-joined string.

## What is still placeholder (not real yet)
- Voice is a tone, not speech; music is a two-tone pad; footage is a generated test pattern (or any local file passed with `--footage`). Real TTS (Edge/Azure), real stock (Pixabay), and real music need keys/accounts — none created in this phase.
- True peak is low (-11.49 dBTP) because the placeholder audio is quiet; it will be re-measured with real voiceover.
- Render speed ~1.6× realtime on this VM — a 60 s video takes ~95 s. Acceptable for 1 video/day; GitHub Actions runners (4 CPU) should be faster, to be measured in Phase 8.

## Next step
Phase 5 — content verification (Tanzil/AlQuran Cloud, sunnah.com key request, World Bank/IMF, needs-review queue). Requires the sunnah.com API key request to be started early (approval time unknown) — a user decision.
