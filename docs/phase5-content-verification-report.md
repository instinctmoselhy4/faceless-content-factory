# Phase 5 — Content Verification Report
**Date:** 2026-12-03 · **Status:** APPROVED by the user 2026-12-03 · **Scope:** verification engine + needs-review gate + produce integration. No accounts created, no keys obtained. The sunnah.com API key was requested 2026-12-03 via GitHub issue sunnah-com/api#4625 (status Backlog, awaiting maintainer reply; daily check set up).

## What was built
- `src/factory/verify.py` — Quran, hadith and economic verifiers + report/orchestration:
  - **Quran:** `QuranVerifier` against a pinned local copy (`sources/quran-uthmani.txt`, 6236 ayahs). Exact string comparison is the gate; a letters-only comparison (tatweel/diacritics/alef variants stripped) is a secondary signal. A quote that matches letters-only but not exactly is MISMATCH → needs human review, never silently passed.
  - **Cross-check:** the pinned text is compared against two live APIs (AlQuran Cloud same edition, Quran.com Uthmani). Policy (fixed during this phase, see §4): the cross-check guards against a *corrupt pinned copy*, not orthography — it passes on letters-only match, fails only when the words differ.
  - **Hadith:** `SunnahComClient` (implemented, returns UNVERIFIED without a key — never guesses) + `FallbackHadithClient` (fawazahmed0/hadith-api via jsDelivr CDN, no key, per-hadith JSON cached under `sources/hadith/`).
  - **Economics:** `WorldBankClient` (API v2, public, no key) + `EconomicVerifier` with per-claim tolerance; the report carries the data date and the source value.
  - **Gate:** `VerificationReport.needs_review` is true unless every result is VERIFIED. `produce --claims-file` runs verification as a `fact-check` job, writes `<run>-verification.json`, records verified sources in the DB, and sets the video status to `needs_review` on any non-verified claim. Without a claims file the Phase 4 behaviour is unchanged.
- `tests/test_phase5.py` — 22 tests (offline by default; live tests run with `FACTORY_LIVE=1`).
- Pinned sources: `sources/quran-uthmani.txt` (sha256 `d55413be…c4a492`), `sources/quran-uthmani-raw.json` (sha256 `0df03e1d…f4195f`, the provenance), `sources/hadith/ara-bukhari-1.json`, `tests/fixtures/{bukhari-1,wb-egy-gdp-growth}.json`.

## Acceptance evidence
- **Tests: 74 passed, 2 skipped (live tests, run separately), 0 failed** (full suite, 60.3 s). With `FACTORY_LIVE=1`: **22/22 Phase 5 tests passed**, including live cross-check and live World Bank fetch.
- **Live evidence (2026-12-03):**
  - World Bank: Egypt GDP growth 2024 = **2.399%**, 2023 = 3.760% (`NY.GDP.MKTP.KD.ZG`).
  - AlQuran Cloud `quran-uthmani` 1:1 matches the pinned copy **exactly**; Quran.com Uthmani matches **letters-only** (dagger-alef rendered with tatweel).
  - Bukhari #1 (fawazahmed0) matches **exactly** (630 chars, isnad + matn).
- **Demo video:** `output/produce-general-3.mp4` — 32.6 s, 1080×1920, 7.4 MB, voice `mock-voice-ar-eg-1`, QC 10/10 PASS, verification **5/5 VERIFIED** (Quran 2:255 exact, 2 cross-checks, hadith Bukhari #1 exact, economic 2.4 vs 2.399), status **ready-for-review**. Script + claims: `phase5-demo/script_verified.txt`, `phase5-demo/claims_verified.json`.
- **Negative path (tests):** a wrong Quran quote → MISMATCH → produce status `needs_review`; a claim with no source → UNVERIFIED → `needs_review`.

## Tanzil download is dead (finding)
- The direct file URL `tanzil.net/pub/quran/quran-uthmani.txt` returns **404**, and the download form endpoint `download.php` (found in the `tanzil-downloader` source) also returns **404**; the plain-HTTP POST timed out after 120 s. Tanzil's site was redesigned and the old download paths are gone.
- The pinned copy therefore came from **AlQuran Cloud's full-Quran endpoint, edition `quran-uthmani`** — the same Tanzil Uthmani v1.1 text, served as JSON. Licence (CC BY 3.0) and attribution are preserved in the file header. The raw JSON is kept as provenance so the derivation can be re-checked.

## Bugs found and fixed during the phase
1. **Cross-check policy bug (found by the demo):** the first demo run went to `needs_review` because Quran.com's orthography differs from the pinned copy — a systematic, known difference, not a content error. Fixed: cross-check passes on letters-only match; only a word-level difference is MISMATCH.
2. **Quran.com returns 403 to the default urllib user-agent.** Fixed by sending a `User-Agent` header on all verification requests.
3. **Hand-typed Arabic in tests is unreliable:** diacritic combining order in typed strings silently failed to match the source text, making two "mismatch" tests pass vacuously. Fixed by constructing variants programmatically (insert U+0640 before U+0670; build the altered quote from the letters-only form).
4. **Produce bug:** the verification-recording loop rebound the `result` variable (render dict), crashing the return. Fixed by renaming the loop variable.

## What is still missing / needs the user
- **sunnah.com API key — REQUESTED 2026-12-03** via GitHub issue [sunnah-com/api#4625](https://github.com/sunnah-com/api/issues/4625) ("Request for API access: instinctmoselhy4", status Backlog). No key issued yet; a daily check for a maintainer reply is set up.
- No fatwa/ruling logic exists anywhere in the verifier — by design; the verifier only compares quoted text.
- IMF data is not implemented yet (World Bank covers the economic niche for now); the IMF SDMX client is still open.
- Real TTS/stock/music are still placeholders (Phase 4).

## Draft: sunnah.com API key request (for the user to file)
> Subject: API key request — non-commercial educational video project
>
> Hello, I run a small non-commercial faceless educational video project in Arabic (general knowledge, religious and economic topics, one short video per day). I would like an API key to verify hadith quotations verbatim against sunnah.com before publishing, so that no hadith is ever quoted from memory. Expected volume is very low (a few lookups per day, one collection at a time). Could you please issue a key, and let me know any attribution or rate-limit conditions? Thank you.
>
> File it at: https://sunnah.com/developers (follow the key-request link there; it opens a GitHub issue).
