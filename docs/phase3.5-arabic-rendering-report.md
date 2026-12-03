# Phase 3.5 — Arabic Rendering Test Report
**Date:** 2026-12-03 · **Status:** PASSED, with one fix applied (see §4) · **Method:** real FFmpeg render + visual frame inspection (all 9 test cases inspected by eye).

## Test video
- File: `phase3.5-test/test_36s.mp4` — 36.0 s, 1080×1920, H.264 (libx264 veryfast, CRF 23), 30 fps, yuv420p, AAC 48 kHz 128k, 8.5 MB.
- Render time: 23.9 s wall for 36 s video (~1.5× realtime) on this VM.
- Background: moving test footage (scale/crop to 1080×1920) + sine audio through single-pass `loudnorm=I=-16:TP=-1.5:LRA=11`.
- Subtitles: burned with the `ass` filter (libass + HarfBuzz shaping).
- Measured loudness of the file: **-16.05 LUFS integrated** (target -16 — on target). True peak -10.36 dBTP is low only because the test tone is quiet; real voiceover loudness will be measured in Phase 4.
- ASS source: `phase3.5-test/test_ar.ass` (9 dialogue lines, 4 s each, 3 fonts, 2 vertical positions).

## Results per case (all frames inspected visually)

| # | Time | Case | Font / Position | Verdict |
|---|---|---|---|---|
| 1 | 0–4 s | Diacritics: بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ | Noto Sans Arabic Bold 64, MarginV 700 | PASS — letters connected, RTL correct, diacritics and dagger-alif render in place |
| 2 | 4–8 s | Punctuation: ، and ؟ | Sans Bold 64, MarginV 700 | PASS — Arabic comma sits at the left end after its word; ؟ at the left end of the last line; wrapping to 2 lines works |
| 3 | 8–12 s | Mixed + numbers: 5% في 2026، (World Bank). | Sans Bold 64, MarginV 700 | PASS — "5%" and "2026" in correct order, (World Bank) as a correct LTR run, final "." at the far left |
| 4 | 12–16 s | English inside: AI / Machine Learning | Sans Bold 64, MarginV 700 | PASS — Latin runs render in a matching sans face, placement correct |
| 5 | 16–20 s | Numbers: 1,250 جنيهًا، 20% | Sans Bold 64, MarginV 700 | PASS — "1,250" keeps its comma order, "20%" correct, ":" sits correctly after its word |
| 6 | 20–24 s | Long sentence + «» quotes, wraps 2 lines | Sans Bold 64, MarginV 700 | PASS — opening « on the right, closing » + "." on the left; both lines inside the safe band |
| 7 | 24–28 s | Same sentence as #2 | Noto Naskh Arabic Bold 64, MarginV 700 | PASS — traditional style, readable, punctuation correct |
| 8 | 28–32 s | Same sentence as #2 | Noto Kufi Arabic Bold 64, MarginV 700 | PASS — geometric style, readable; best kept for titles/short lines, not body text |
| 9 | 32–36 s | Low position demo | Sans Bold 64, MarginV 180 | **FAIL (intentional)** — text sits at y≈1740–1800, deep inside the bottom UI zone where Instagram's caption/buttons cover it |

Frames inspected: `phase3.5-test/frame_{2,6,10,14,18,22,26,30,34}s.png`.

## Safe-zone rule (established by this test)
- Reels UI hypothesis used: top 14% (y < 269) and bottom 35% (y > 1248) are covered.
- **Safe position: Alignment 2 (bottom-center), MarginV 700** at font size 64 — 1-line text sits ~y 1130–1220, 2-line text ~y 1070–1220, both above the y=1248 line. Verified on frames 2–30 s.
- **Unsafe: MarginV 180** (the Phase 1 test position) — text at y≈1740–1800, covered by UI. Rejected for all templates.
- General rule for Phase 4 templates: the subtitle block's bottom edge must stay above y=1248 (65% of height); side margins 90 px each side are kept (text never touches the 6% side zones).

## Font decision (for Phase 4)
- **Primary: Noto Sans Arabic Bold** — cleanest at small sizes, best Latin fallback match, correct shaping.
- **Noto Naskh Arabic Bold** — for religious/classical content (fits the tone, still readable).
- **Noto Kufi Arabic Bold** — titles and short lines only (decorative, wider letterforms).
- All three are already installed system-wide; no download needed.

## Fix applied
- Phase 1's MarginV 180 placement is **rejected**. All Phase 4 templates must use the safe position (MarginV 700 at font 64, scaled for other sizes/lines). No code change was needed in this phase — the rule is recorded here and will be enforced by the template code in Phase 4.

## What was NOT tested here
- Real voiceover audio (sine tone only); real stock footage (test pattern only); subtitle timing sync against real speech (needs TTS word timings — Phase 4); a real Instagram upload (needs Phase 7 test account). Safe-zone percentages are the third-party hypothesis from Phase 2, confirmed visually against the frame geometry but not yet against a live Reel UI.
