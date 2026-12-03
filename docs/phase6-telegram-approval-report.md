# Phase 6 — Telegram Approval Report
**Date:** 2026-12-03 · **Status:** COMPLETE, awaiting review · **Scope:** Telegram approval loop (send for review, callback polling, decision recording) with a deterministic mock. No accounts created, no keys obtained, no live Telegram contact. The live test (real bot token + real reviewer id) is explicitly out of scope — the user provides those later.

## What was built
- `migrations/002_telegram.sql` — `telegram_state` (key/value, holds the `getUpdates` offset), `processed_callbacks` (`callback_query_id` PRIMARY KEY, `update_id` UNIQUE, decision/action/reviewer/result), and `approvals.telegram_message_id` (the review message carrying the keyboard). **Placement decision:** all poller state lives in the DB, not on disk — it survives the ephemeral VM and works from a GitHub Actions runner later, which is exactly why Phase 2's design put the offset in the DB. Migration 002 applies cleanly on an empty DB (`[1, 2]`) and re-apply is a no-op.
- `src/factory/telegram.py` — `TelegramClient` interface (`send_video`, `send_message`, `get_updates`, `answer_callback_query`, `edit_message_reply_markup`), a real `TelegramBotClient` (stdlib urllib only; multipart upload for `sendVideo`; token passed in, never stored), `build_callback_data` / `parse_callback_data`, `build_keyboard`, `build_review_caption` (≤1024 chars) and `build_review_text` (≤4096 chars, Arabic).
  - `callback_data` carries only an opaque decision id + nonce: `approve:<uuid>:<nonce>` (53 bytes), `reject:…` (52), `changes:…` (53) — all inside the 64-byte Bot API limit. Nothing in the button is trusted; hash/versions are re-read from the DB.
  - The review message carries title, status, script/caption versions, full sha256, verification status, sources (kind + URL + data date, max 8 shown), and the line "عدم الرد لا يعني الموافقة — لن يُنشر الفيديو بدون موافقة صريحة."
- `src/factory/review.py` — the loop:
  - `send_for_review()`: binds the current (sha256, script version, caption version), sends the video (short caption) + review message (sources, verification, keyboard), stores `telegram_message_id`. Re-sending a *pending* review **reissues** the same approval row with a fresh decision id + nonce (voiding the old buttons — `approvals.video_id` is UNIQUE, so there is never a second row); re-sending an already-decided video is refused.
  - `handle_callback()`: allowlist check → decision lookup → nonce check → staleness re-check (current sha/script/caption vs the bound values) → `decide_approval()` → buttons disabled via `editMessageReplyMarkup` (empty keyboard) → `answerCallbackQuery`. Every outcome is recorded in `processed_callbacks`; a re-delivered `callback_query_id` returns `duplicate` without touching the decision.
  - `poll_once()`: reads the stored offset, fetches unconfirmed updates, advances the offset past each handled update. A handler error stops the batch *without* advancing past the failed update, so Telegram re-delivers it next run (updates are kept 24 h).
  - `review_status()`: video + approval state + `is_approval_valid()` against current values.
  - `TelegramApprovalChannel` implements `ApprovalChannel.send_for_review` (the `summary` argument is accepted for the interface only; the DB is authoritative).
- `src/factory/mocks.py` — `MockTelegramClient`: deterministic in-memory stand-in (sequential `mock-tg-N` message ids, scriptable update queue, records sent videos/messages/answers/edits). No network modules in its source.
- `src/factory/db.py` — `get_state`/`set_state`, `get_processed_callback`/`record_processed_callback`/`count_processed_callbacks`, `get_latest_script`, `get_latest_caption_version`, `list_sources`, `get_asset`, `reissue_approval`, `set_approval_message_id`.
- `src/factory/cli.py` — `review send --video-id N`, `review poll --once`, `review status --video-id N`. Token and reviewer id come only from env (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_REVIEWER_ID`, placeholders already in `.env.example`); `--mock` runs the whole loop offline, and `--updates-file` feeds scripted updates to a mock poll. `produce` default behaviour is unchanged; sending for review stays opt-in.
- `tests/test_phase6.py` — 25 tests. `tests/test_db.py` updated: migration expectation `[1]` → `[1, 2]` and the expected-table set gains the two new tables.

## Acceptance evidence
- **Tests: 99 passed, 2 skipped (live tests, run separately), 0 failed** (full suite, 63.0 s). Phase 6 added 25 tests; the 74 pre-existing tests still pass.
- **No-network proof:** inside `unshare -n` the connectivity check fails (`OSError: [Errno 101] Network is unreachable`) and all 25 Phase 6 tests pass (0.46 s). `test_mocks_use_no_network_modules` still passes; the mock client source references no socket/urllib/requests.
- **End-to-end demo (mock, real CLI):** `phase6-demo/run_demo.py` + `phase6-demo/transcript.txt`:
  - Registered the Phase 5 demo video (`output/produce-general-3.mp4`, sha256 `df348119…`) as video 1, then:
  - `review send --mock` → decision `928fd9fc-78f5-41ca-9773-01aba1621ba3`, video message `mock-tg-1`, review message `mock-tg-2`, status pending.
  - `review poll --once --mock` with an approve callback → `received: 1 processed: 1 duplicates: 0`, offset `2`.
  - `review status` → `approval: approved`, `decided_by: reviewer-placeholder-001`, `approval valid: True`.
  - Second identical poll → `received: 0` (offset already advanced; nothing re-delivered). Duplicate delivery *within* one batch is proven by the pytest test (`processed 1, duplicates 1`).
- **Negative paths (tests):** non-allowlisted reviewer → `unauthorized`, approval stays pending, buttons untouched; same `callback_query_id` twice → `duplicate`, one decision; approve then reject → `already_decided`; video sha changed after send → `stale`, stays pending; script v2 added after send → `stale`; wrong nonce → `bad_nonce`; unknown decision id → `unknown_decision`; re-send after stale voids old buttons (`unknown_decision`) and the new button decides.
- **Secrets scan:** same patterns as Phase 3 → no matches. `.env.example` still holds empty placeholders only; no token or id is hardcoded anywhere (the only reviewer id in code is the Phase 3 placeholder `reviewer-placeholder-001`).

## Bugs found and fixed during the phase
1. **Pre-existing migration test assumed one migration:** `test_migrations_apply_on_empty_db` asserted `[1]`; with 002 it returns `[1, 2]`. Updated the test and the expected-table set. Production code was never at fault.
2. **CLI test used the wrong database's niche:** the `niche_id` fixture belongs to the fixture DB, so using it in the CLI test's fresh DB raised an FK `IntegrityError`. Fixed by upserting the niche into the test DB itself.
3. **Demo script assumed integer message ids:** the mock returns string ids (`mock-tg-2`); `int()` raised `ValueError`. Fixed in the demo script only — production code passes ids through opaquely.
4. **pytest vanished again:** the system-wide `pip install --break-system-packages pytest` did not survive a VM replacement (same as 2026-12-03, recorded in `AGENTS.md`). Reinstalled pytest 9.2.0 from PyPI and the suite passed again. Durable fix (venv under `~/workspace/`) is still open.
5. **Two unused imports** (`TelegramError` in `review.py`, `urllib.parse` in `telegram.py`) — removed after the first test run.

## What is still missing / needs the user
- **Real bot token + reviewer Telegram id — NOT provided.** The CLI reads them from `TELEGRAM_BOT_TOKEN` / `TELEGRAM_REVIEWER_ID`. No live Telegram call has been made; the real `TelegramBotClient` (multipart `sendVideo`, `getUpdates`, `answerCallbackQuery`, `editMessageReplyMarkup`) is implemented but untested against the live API.
- **No continuous poller/host yet.** Only `poll --once` exists. The Phase 2 recommendation (scheduled polling via GitHub Actions, offset in DB) is the next hosting step; this phase deliberately built only the loop, not the scheduler.
- **"Request changes" has no free-text note.** A callback carries no text; the decision is recorded with `note=None`. Capturing the reviewer's note (force-reply / next-message capture, per Phase 2 §A.6) is future work.
- **Publish is not wired.** Approval validity is checkable (`review status`, `is_approval_valid`), but no Phase 7 publisher consumes the decision yet.
- **Design decision, not a bug:** `review send` accepts a video in any status (`ready-for-review` or `needs_review`) and the message shows the status — the reviewer, not the CLI, judges whether a `needs_review` video deserves a look.

## Open questions
1. Should `review send` refuse videos whose status is `needs_review` (QC/verification failed), or stay permissive as now?
2. Should the poller be scheduled via GitHub Actions cron (Phase 2 recommendation) in the next phase, or is a different host planned?
3. For "request changes", is a free-text note required before Phase 7, or is the bare `changes_requested` decision enough?

## Confirmation checklist
- [x] No accounts created; no API keys, tokens, or credentials created, requested, or stored.
- [x] No network calls to any external service by the code, dry run, or tests (proven above; the only network use in this phase was the `pip install pytest` from PyPI).
- [x] No GitHub remote changes; nothing pushed. Local git only.
- [x] Dependencies: stdlib + PyYAML + pytest only.
- [x] All project files under `~/workspace/faceless-factory/`; `docs/` Phase 1–5 reports untouched (only read). Demo DB under `data/` (git-ignored) was used for the evidence run; `git status` shows only the intended new/modified files.
- [x] Nothing out of scope: no Phase 7 work started; `produce.py` default behaviour unchanged.
- [x] Every claim above is backed by real output shown in this report. No skipped, xfail, or disabled tests beyond the 2 pre-existing live tests.
