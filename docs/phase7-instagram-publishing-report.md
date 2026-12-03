# Phase 7 — Instagram Reels Publishing Report
**Date:** 2026-12-03 · **Status:** COMPLETE, mock-first — live test not done · **Scope:** Instagram Reels publishing (container → poll → publish) wired to the approval gate, with a deterministic mock. No accounts created, no keys obtained, no live Instagram contact, no hosting account. The live test (real Instagram Professional account + Meta app + public video URL) is explicitly out of scope — the user provides those later.

## What was built
- `src/factory/instagram.py` — `InstagramClient` interface (`create_container`, `container_status`, `publish_container`, `get_media`) and a real `InstagramGraphClient` (stdlib urllib only; API version v27.0 on `graph.instagram.com`; token + IG user id passed in, never stored in code).
  - `create_container`: POST `/{ig-user-id}/media` with `media_type=REELS`, `video_url`, `caption`, optional `cover_url` / `thumb_offset` / `share_to_feed` → container id.
  - `container_status`: GET `/{container-id}?fields=status_code` → `IN_PROGRESS` / `FINISHED` / `ERROR` / `EXPIRED` / `PUBLISHED`.
  - `publish_container`: POST `/{ig-user-id}/media_publish` with `creation_id` → media id.
  - `get_media`: GET `/{media-id}?fields=id,media_type,media_url,permalink,timestamp`.
  - The access token travels as an `access_token` parameter (the documented Graph API pattern); GET params go in the query string, POST params in a form-encoded body. Graph error bodies (`{"error": {"message": ...}}`) and HTTP errors surface as `InstagramError` with the code and message.
- `src/factory/publish.py` — `publish_video()` and `publish_status()`:
  - **Gate (checked before any API call, refusals raise `PublishError`):** video exists; no publish_log row already `published` for it; an approval row exists; its status is `approved`; the video status is `ready-for-review`; `is_approval_valid()` still holds against the current (sha256, script version, caption version); the video file exists on disk; a public video URL base is configured (`INSTAGRAM_VIDEO_URL_BASE` env or `--video-url-base`), joined with the video filename. A video with no configured public URL is refused naming the missing setting.
  - **Flow:** create container → poll once per minute in real runs (max 5 polls, ~5 min) until FINISHED → publish → record the publish_log row (`decision_id`, container id, media id, public URL, `published_at`) and set the video status to `published`. The caption is the latest caption text + hashtags, falling back to the video title when no caption row exists.
  - **Never publish before FINISHED.** A container reporting ERROR or EXPIRED sends the video to `needs_review`, writes an error row and a failed publish_log row, and is never published. A container reporting PUBLISHED is also never re-published (its media id is unknown to us — recorded as a failure for manual resolution). An unknown status string fails the same way.
  - **Poll timeout:** if the container is still IN_PROGRESS after `max_polls`, the run returns `poll_timeout` with the container id recorded — the video stays `ready-for-review`, and a later run resumes polling the same container instead of creating a new one.
  - **Idempotency:** `publish_log.decision_id` is UNIQUE. A second publish attempt for an already-published decision returns the stored outcome (`already_published`) and makes no API call. A failed attempt may be retried after a human re-queues the video (sets it back to `ready-for-review`): the same row is updated, never duplicated.
  - `publish_status()`: video + approval state + `is_approval_valid()` + latest publish_log row, mirroring `review_status()`.
  - Design note: the Phase 3 `Publisher.publish(video_url, caption)` ABC cannot express the approval gate (it takes no video id), so `publish_video()` is the operative API and no adapter was added; inventing one would hide the gate.
- `src/factory/mocks.py` — `MockInstagramClient`: deterministic in-memory stand-in (sequential `mock-ig-container-N` / `mock-ig-media-N` ids, scriptable container lifecycle, default `["IN_PROGRESS", "FINISHED"]`, scriptable ERROR/EXPIRED outcomes; all calls recorded). Its `publish_container` refuses a container whose last polled status was not FINISHED, exactly like the real flow must. No network modules in its source.
- `src/factory/db.py` — new Repository getters: `get_latest_caption`, `get_publish_log_by_decision`, `get_publish_log_by_video`, `update_publish_log` (retry/resume updates the same row; `decision_id` stays UNIQUE).
- `src/factory/cli.py` — `publish --video-id N` (real client from env `INSTAGRAM_ACCESS_TOKEN` + `INSTAGRAM_USER_ID`; `--mock` runs the loop offline; `--video-url-base`, `--poll-interval-seconds` default 60, `--max-polls` default 5; mock runs never sleep) and `publish status --video-id N`. Exit codes: 0 published/already_published, 1 flow failed or poll timeout, 2 gate refusal / missing credentials.
- `.env.example` — added empty placeholders only: `INSTAGRAM_ACCESS_TOKEN=`, `INSTAGRAM_USER_ID=`, `INSTAGRAM_VIDEO_URL_BASE=` (plus the pre-existing `INSTAGRAM_APP_ID=`).
- `tests/test_phase7.py` — 31 tests.

## Acceptance evidence
- **Tests: 133 passed, 2 skipped (pre-existing live tests), 0 failed** (full suite, 62.3 s). Phase 7 added 31 tests; the 102 pre-existing tests still pass.
- **No-network proof:** inside `unshare -n` the connectivity check fails and all 31 Phase 7 tests pass (0.52 s). `test_mock_instagram_client_uses_no_network_modules` still passes; the mock client source references no socket/urllib/requests.
- **End-to-end demo (mock, real CLI):** `phase7-demo/run_demo.py` + `phase7-demo/transcript.txt`:
  - Registered the Phase 5 demo video (`output/produce-general-3.mp4`, sha256 `df348119…`) as video 1, approved it with the placeholder reviewer, then:
  - `publish --mock --video-url-base https://example.invalid/videos` → `published`, container `mock-ig-container-1`, media `mock-ig-media-1`, public URL `https://example.invalid/videos/produce-general-3.mp4`, polls 2.
  - `publish status` → `video status: published`, `approval: approved`, `approval valid: True`, `publish: published container mock-ig-container-1 media mock-ig-media-1`.
  - Second identical publish → `already_published` with the same container/media ids, no second API call.
  - The `example.invalid` base is a non-routable placeholder and is never fetched; no hosting account exists.
- **Negative paths (tests):** pending / rejected / changes_requested approvals → refused, zero API calls; no approval → refused; stale sha → refused; stale caption (v2 added after approval) → refused; `needs_review` video → refused; missing video file → refused; missing `INSTAGRAM_VIDEO_URL_BASE` → refused naming the setting; unknown video → refused; ERROR / EXPIRED / PUBLISHED / unknown container status → failed, video `needs_review`, never published; poll timeout → no publish call, container recorded for resume; resume reuses the recorded container; retry after failure updates the same publish_log row (decision UNIQUE preserved); duplicate publish returns the stored outcome with no new API call.
- **Real client wiring (monkeypatched transport, no network):** create container posts the exact Graph URL with `media_type=REELS`, `video_url`, `caption`, optional `cover_url`/`thumb_offset`/`share_to_feed`, and `access_token`; status and publish use the right methods, paths and params; a Graph error body raises `InstagramError` carrying the HTTP code and message; missing token/user id raises at construction.
- **Secrets scan:** same patterns as Phase 3 → no matches. `.env.example` holds empty placeholders only (verified byte-wise: every value length 0); no token, id, or real handle is hardcoded anywhere (the only reviewer id in code is the Phase 3 placeholder `reviewer-placeholder-001`); no `.env`, `*.db`, or live-state file is tracked.

## Bugs found and fixed during the phase
1. **My import edit clobbered an existing import:** adding the instagram import to `mocks.py` replaced the `from .telegram import TelegramClient` line, breaking collection with `NameError`. Fixed by importing both. Production code was never at fault; the test run caught it immediately.
2. **Mock attribute name tripped the no-network test:** the mock recorded `media_requests`, and the source-level test forbids the token `requests` (as in the `requests` library). Renamed to `media_lookups`. The test exists precisely to catch this class of slip.
3. **Resume test script never finished:** the test scripted 10× `IN_PROGRESS` but expected the container to report FINISHED on the second run — the script was not exhausted. Fixed the test to script a single `IN_PROGRESS` (script exhausted → FINISHED on resume). Production code was never at fault.
4. **Retry-after-failure hit the gate by design:** a failed publish sends the video to `needs_review`, and the gate only publishes `ready-for-review` videos, so a naive retry is refused. This is correct behaviour, not a bug: a human must review the failure and re-queue the video. The test now simulates that re-queue explicitly (`set_video_status` back to `ready-for-review`), and the open question below asks whether a re-queue command is needed.
5. **GET with a form body:** the first draft of the real client's `_request` sent POST-style form bodies on GET calls. Fixed before any test ran: GET params go in the query string, POST params in a form-encoded body.
6. **pytest was present this time:** 9.2.0 survived (no reinstall needed), unlike Phases 3–6.

## What is still missing / needs the user
- **Live Instagram test — NOT done.** Needs: an Instagram Professional account (Business or Creator) + a Meta app (App ID/Secret, `config_id`, Instagram Account ID) + a System User Access Token with `instagram_basic` + `instagram_content_publish`, and a public URL for the video file. The real `InstagramGraphClient` (container create/poll/publish/get_media) is implemented and unit-tested against a monkeypatched transport, but has never touched the live Graph API.
- **Temp-host decision D3 — still the user's call.** The publish flow needs a public HTTPS URL the Instagram fetcher can GET. Per Phase 2 §6, Cloudflare R2 is best on price/egress but **needs a card/subscription to enable**; Backblaze B2 is the fallback. No hosting account has been created and no URL is hardcoded; the demo uses the non-routable `example.invalid` placeholder.
- **No continuous poller/host yet.** Only single `publish` runs exist. The poll loop (once/minute, max ~5 min) runs inside one CLI invocation; a scheduled runner (Phase 2 recommendation: GitHub Actions) is still future work, as is any retry scheduler.
- **No re-queue command.** After a failed publish the video sits in `needs_review` until a human resets it to `ready-for-review` (currently a direct DB update). See open question 1.
- **AI-label duty unresolved (Phase 2 §7.3).** Whether the Graph API can set an AI label on a Reel is still UNKNOWN; v27.0 added `is_ai_generated` for Facebook Page post edits only. A realistic AI voiceover may trigger Meta's labelling duty — the live test must check this before any real publish.
- **Publishing cap not queried.** The live `content_publishing_limit` endpoint (Phase 2 §7.2: plan to 50/day, query live) is not called anywhere yet; at 1–5/day it is not a constraint, but the check belongs in the live phase.

## Open questions
1. Should a failed publish be retryable from the CLI (e.g. a `publish retry` that re-queues a `needs_review` video after human review), or is a manual status reset enough?
2. For the live test, is the Instagram account a fresh test account or the user's real account, and which temp host (R2 with card vs B2) is approved for D3?
3. Should `publish` refuse videos whose verification status is not `verified` (the gate currently checks approval validity + `ready-for-review` status only), or is the approval itself sufficient?

## Confirmation checklist
- [x] No accounts created; no API keys, tokens, or credentials created, requested, or stored.
- [x] No network calls to any external service by the code, dry run, tests, or demo (proven above; no `pip install` was needed in this phase). The only network-adjacent code is the real client, exercised solely through a monkeypatched transport.
- [x] No GitHub remote changes; nothing pushed. Local git only (commit only, per the phase brief).
- [x] Dependencies: stdlib + PyYAML + pytest only.
- [x] All project files under `~/workspace/faceless-factory/`; `docs/` Phase 1–6 reports untouched (only read); `phase6-live/` untouched. Demo DB under `data/` (git-ignored); `git status` shows only the intended new/modified files.
- [x] Nothing out of scope: no Phase 8 work started; `produce.py` and `review.py` default behaviour unchanged.
- [x] Every claim above is backed by real output shown in this report. No skipped, xfail, or disabled tests beyond the 2 pre-existing live tests.
