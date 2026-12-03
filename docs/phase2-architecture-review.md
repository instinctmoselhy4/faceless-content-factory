# Phase 2 — Architecture Review (Faceless Content Factory)
**Date:** 2026-12-03 · **Status:** FOR REVIEW — NOT APPROVED · **Phase:** Design only, no code, no accounts, no credentials, nothing installed
**Labels used throughout:** **VERIFIED** = read in an official source on 2026-12-03 (URL given) · **ESTIMATE** = calculation with stated assumptions · **UNKNOWN** = not verified, needs a Phase 3 test · **THIRD-PARTY** = a secondary source quoting an official one, not directly verified.

Project parameters (from the user, unchanged): 1 video/day to start, target 5/day; 9:16, 1080×1920, Arabic, 30–60 s, voiceover + Arabic subtitles + effects + caption + hashtags; niches religious / economic / general, config-driven; Telegram human approval before any publishing; zero recurring cost priority.

## 0. What was actually done in Phase 2
- 5 research workstreams, all against current official docs on 2026-12-03: orchestration/GitHub Actions, Telegram + storage + database, Instagram/Graph API/policy, LLM/TTS/media/music, content-verification sources + security.
- 1 local benchmark, production-like (see §5.4): 15 s, 1080×1920, moving test footage, scale/crop, fades, burned Arabic ASS subtitles, loudnorm, 48 kHz audio — **12.1 s wall time (~1.24× realtime), 3.5 MB, ~1,795 kbps**. Stored at `~/workspace/faceless-factory/phase2-scratch/bench_15s.mp4` with `bench_ar.ass`. This VM (4 vCPU) is a proxy only — GitHub public runners are 4 CPU/16 GB, private runners 2 CPU/8 GB (VERIFIED, docs.github.com).
- Full workstream notes saved in `~/workspace/faceless-factory/docs/`: `phase2-telegram-storage-database.md`, `phase2-content-verification-security.md`, plus `phase1-environment-report.md`.

---

## 1. System architecture

### 1.1 Diagram (data flow)
```
Config (niches/*.yaml, accounts/*.yaml)
        │
        ▼
┌─ Idea Generation (LLM, batched 10/call, dedup vs topics_used) ─┐
│  Topic Research (structured sources only — §10)                 │
│  Script v1 (LLM draft, no Quran/hadith text from memory)       │
│  Fact Check (retrieve verbatim text/figure, compare exactly)   │
│  → FAIL → needs-review queue (never auto-publish)               │
└──────────────────────────────┬──────────────────────────────────┘
                               ▼
 Voice (Edge TTS primary, Azure F0 fallback; word timings) → audio 48 kHz
 Stock media (Pixabay API primary; Pexels only if user already has a key)
 Music (vetted Pixabay/FMA CC-BY/CC0 library, per-track licence record)
        │
        ▼
 Video render (FFmpeg: templates, ASS subtitles, loudnorm, 1080×1920)
        │  QC: ffprobe spec check, Arabic frame check, loudness, duration, size
        ▼
 SQLite/Turso record: video_id, sha256, script_version, caption_version, sources
        │
        ▼
 Telegram review (video ≤50 MB + script + caption + hashtags + sources + verification report)
        │  Approve / Reject / Request Edit (note → regeneration, new versions)
        │  Approval bound to (video_id, sha256, script_version, caption_version)
        ▼
 Temporary public host (R2 primary / B2 fallback) → public URL check
        │
        ▼
 Instagram Graph API: create container → poll FINISHED → publish → publish_log
        │  (idempotency key decision_id; unique constraint blocks double-publish)
        ▼
 Analytics + daily report (produced / approved / rejected / published / errors / quota / cost)
```

### 1.2 Core principles
- **Python modules are the single core.** Rendering, TTS, verification and approval state are Python; every other service is a replaceable adapter behind an interface (LLM provider, TTS engine, stock source, storage host, publisher). Adding TikTok/YouTube Shorts later = a new publisher adapter + config, no core rewrite.
- **Config-driven niches/accounts:** `config/niches/*.yaml` + `config/accounts/*.yaml` (language/dialect, tone, allowed sources, templates, voices, hashtags, schedule, approval rules). No code change to add a niche or page.
- **State lives in a database, never in process memory.** The VM is ephemeral; every job is idempotent and resumable from DB checkpoints.
- **No step auto-publishes.** Approval is a separate, state-driven step; a timeout is never approval.

---

## 2. Technology stack and justification

| Layer | Choice (recommendation, NOT approved) | Why | Fallback |
|---|---|---|---|
| Orchestrator | Python modules + scheduler (Muse cron for dev, GitHub Actions for production) | Full FFmpeg/TTS control, $0, testable locally; see §3 | n8n self-hosted later only if visual editing becomes worth a host |
| LLM | Gemini Flash-Lite / Flash (free tier) | Free, no card for free tier (see §8); Arabic capable | Groq gpt-oss-20b (free, 30 RPM / 1,000 RPD — VERIFIED Groq docs via search) |
| TTS | Edge TTS primary | $0, no key, Egyptian voices ar-EG-Salma/Shakir, word timings | Azure Speech F0 (500k neural chars/mo free — VERIFIED) |
| Subtitles | TTS word timings primary; faster-whisper local fallback/verification | No extra API cost; Whisper runs on CPU for 45 s clips | Groq hosted Whisper ($0.04/hr — VERIFIED) |
| Stock | Pixabay API primary | Free API, usable today | Pexels only if user already holds a key — **new key issuance is PAUSED (VERIFIED, Pexels help centre)** |
| Music | Vetted Pixabay Music (no Content-ID shield) + FMA CC-BY/CC0 | Platform-neutral licences, $0 | YouTube Audio Library — Shorts only, Reels coverage UNKNOWN |
| Render | FFmpeg 8.1.2, libx264, libass/HarfBuzz, loudnorm | Already installed, Arabic shaping VERIFIED in Phase 1 | — |
| DB (source of truth) | Turso (hosted libSQL) | Free, no card, SQLite dialect = local dev parity; see §4 | Neon Postgres free (VERIFIED, no card, no idle pause) |
| Local DB | SQLite under /home/hatch | Replica/cache, $0 | — |
| Temp video host | Cloudflare R2 primary, Backblaze B2 fallback | Free egress, 10 GB free; see §6 | GitHub Releases — test only, ToS UNKNOWN |
| Approval | Telegram Bot API, scheduled polling via GitHub Actions | No persistent host needed; see §5 | Cloudflare Workers webhook (later upgrade) |
| Publishing | Instagram Graph API, Unified Login setup | Meta's recommended new setup; no Facebook Page required; see §7 | Instagram Login setup (different permission names) |
| Secrets | GitHub Secrets (environment-level for publish) + local .env (git-ignored) | VERIFIED GitHub docs; see §9 | — |

**Ruled out as production options (with reason):** Make Free (5 MB file cap — a video is ~30–60 MB; 2 scenarios; 1,000 credits/mo — VERIFIED); n8n Cloud (no permanent free tier, €20/mo Starter — VERIFIED); ElevenLabs Free (10k credits/mo ≈ 14 videos/mo, fails at 1/day, no commercial licence — third-party, consistent); Uppbeat Free (3 downloads + 1/mo — insufficient for 150/mo); Google Cloud TTS as primary (free allowance ample, but **billing must be enabled and auto-charges on overage — VERIFIED**); FRED as an economic source (terms forbid storing/caching and forbid use to develop/train AI/ML — VERIFIED terms risk, see §10).

---

## 3. Orchestration — comparison

| Option | Cost 1–5/day | Persistence | Reliability | Observability | Complexity | Failure recovery |
|---|---|---|---|---|---|---|
| **Python + Muse cron trigger** | $0 | SQLite/files under /home/hatch persist; processes do not | Loose timing (±minutes, sometimes early); silent failures possible except in cron.runs | cron.runs + own logs | Low–med | Resume from SQLite checkpoints; re-run via cron.run |
| **Python + GitHub Actions** | $0 in allowance (private ≤3/day comfortably; 5/day marginal) / $0 public | Ephemeral runner — state must live in Turso/repo | Best-effort schedule; delays/drops possible, no SLA; 6 h job cap | Actions UI, logs, 400-day history | Medium | Re-run, idempotent jobs, concurrency groups |
| **n8n self-hosted (Community)** | $0 licence; host cost $0 only on an existing free VM | Postgres/SQLite on host; backup + encryption key needed | Good if host is 24/7; this VM is not | Built-in execution history | High (Docker, Postgres, TLS) | Restart policies; queue mode needs Redis |
| **n8n Cloud** | €20/mo Starter (VERIFIED pricing page) | Managed | Managed | Built-in | Low | Managed |
| **Make** | $0 Free but unusable for video (see §2) | Managed, tiny | Pauses when credits run out | Built-in | Low | Re-run |
| **Hybrid (recommended, NOT approved)** | $0 | Python/SQLite + Turso | Best of both; still best-effort scheduling | Both | Medium | Idempotent jobs + cron.run + Actions re-run |

**VERIFIED GitHub Actions facts (docs.github.com, 2026-12-03):** Free plan = **$12 included compute/month, not a fixed minute quota**; at $0.006/min private Linux 2-core that is ≈2,000 min — a guide equivalence. Public repos: standard runners free/unlimited. Artifact storage 500 MB (shared with Packages), cache 10 GB/repo, retention 90 days default. Job timeout 6 h (GitHub-hosted), 15 min on ubuntu-slim, 5 days self-hosted; workflow run max 35 days. Concurrency 20 (Free). Public ubuntu-latest = 4 CPU/16 GB/14 GB SSD; private = 2 CPU/8 GB/14 GB SSD. Scheduled runs: best-effort, can be delayed (esp. top of the hour) or dropped, no replay; min interval 5 min; default-branch only; public repos auto-disable schedules after 60 days without activity. No payment method on file → usage blocked once allowance is consumed; with one, overage bills.

**Muse runtime cron — what the docs actually say (~/docs/scheduling-and-watching.md, read in full):** polling, not continuous; timing loose; a run is an agent task, not a hosted service; **it cannot host a webhook, long-poll Telegram, or keep a server listening**; if Muse restarts mid-run it resumes when safe or is recorded stopped; a failed run can end with no chat message — check `cron.runs`, not the schedule. No start/end date, no fire-only-when condition. **UNKNOWN:** max run duration, job count/concurrency, any usage quota, whether a 10–20 min render inside one cron run is safe. Fit: daily batch trigger + health checks. Not a precise clock or approval host.

**Muse recommendation (not approved):** Python core, triggered daily by Muse cron for the 1/day dev phase, GitHub Actions as production scheduler/renderer once proven — public repo if the user accepts public workflow code, otherwise private repo with hard `timeout-minutes`, dependency caching, and a $0 spending limit. Defer n8n/Make entirely. The Telegram approval wait must be a separate state-driven step — no option above provides a free, reliable long-poll approval host by itself.

### GitHub Actions workflow design (production)
- Workflows: `produce.yml` (scheduled daily, off the hour e.g. minute 17; `workflow_dispatch` for manual), `poll-approvals.yml` (every 15 min, cheap: DB + Telegram `getUpdates` only, no render), `publish.yml` (triggered by `repository_dispatch` after approval, or by poll-approvals when it finds an approval — one path only, to avoid double triggers).
- Each run: checkout → cache pip/FFmpeg/model deps → restore Turso state → run one video end-to-end (idempotency key per video) → upload video to R2 → send Telegram review → exit. Approval/publish are separate runs.
- Guards: `concurrency` group per account (no overlapping renders), `timeout-minutes` per job, `retention-days: 1` on any video artifact (or none — videos go to R2, not artifacts), secrets only via `${{ secrets.* }}`, third-party Actions pinned to commit SHA.

---

## 4. Database and persistent state

**Design (recommendation, NOT approved):** Turso as source of truth (SQLite dialect, reachable from Actions/Workers/this VM); local SQLite under `/home/hatch` as replica/cache; nightly `VACUUM INTO` / `.dump` exports to R2/B2 + a dated text snapshot in the repo; SQL kept portable so Neon is a drop-in fallback. Workload is tiny: ~7,500 rows/mo vs Turso free 10M writes/mo (ESTIMATE).

| Option | Verdict |
|---|---|
| SQLite under /home/hatch | Good local replica/cache, $0, persists with home. **Not sufficient alone** (unavailable to Actions runners; home loss = data loss). Never `cp` a live DB — use backup API or `VACUUM INTO` (VERIFIED sqlite.org). |
| SQLite committed to Git as live store | **REJECT.** Binary file + merge conflicts + mid-transaction commits + secret exposure. Git only for schema/config and periodic text exports; live `.db` gitignored. |
| GitHub artifacts / cache as store | **REJECT.** 500 MB artifacts / 10 GB cache (VERIFIED), ephemeral, no queries/transactions. Only for passing files between jobs in one run. |
| Turso (hosted libSQL) | **Best fit.** VERIFIED pricing page: "Start free, no credit card required"; Free = 100 DBs, 5 GB, 500M rows read/mo, 10M rows written/mo, 3 GB syncs, 1-day PITR (direct page extract did not render the Free row — corroborated 2026-12-02). Overages off by default → exceeding a metric **blocks** DBs instead of billing. Free DBs archived after 10 days idle — daily runs prevent this. Flag: Turso joined Supabase 2026-10-02; terms may change, re-verify at build. |
| Supabase Postgres Free | Alternative. 500 MB DB, 1 GB storage, 5 GB egress, 2 projects; **auto-pauses after 1 week idle**, no automatic backups on Free (corroborated 2026-11-14). |
| Neon Postgres Free | Best Postgres free tier. VERIFIED neon.com/pricing (upd. 2026-12-01): $0, no card, no time limit, 100 projects, 100 CU-hours/project/mo, 1 GB/project, 5 GB egress/project, scales to zero after 5 min and **does not pause for inactivity**; exceeding limits suspends compute (data kept). |

### Schema (SQLite dialect; tables)
`niches(id, slug, name, language, dialect, tone, allowed_sources_json, template_set, voice, hashtags_json, schedule, approval_required, created_at)` ·
`accounts(id, niche_id, platform, handle, instagram_account_id, status, created_at)` ·
`ideas(id, niche_id, topic, topic_hash UNIQUE, semantic_embedding_ref, status, created_at)` ·
`topics_used(topic_hash PRIMARY KEY, video_id, used_at)` — dedup: normalized topic hash + semantic similarity check before generation ·
`sources(id, video_id, kind, url, retrieved_at, data_date, reference_text, licence)` ·
`scripts(id, video_id, version, text, llm_model, verification_status, created_at)` — versioned, append-only ·
`captions(id, video_id, version, text, hashtags_json, created_at)` — versioned ·
`assets(id, video_id, kind, provider, provider_url, licence, attribution, local_path, sha256)` ·
`videos(id, niche_id, account_id, title, file_path, sha256, duration_s, width, height, template, voice, music_asset_id, status, created_at)` ·
`approvals(id, video_id UNIQUE, decision_id UNIQUE, callback_nonce UNIQUE, script_version, caption_version, video_sha256, status, decided_by_telegram_id, decided_at, note)` ·
`publish_log(id, video_id, decision_id UNIQUE, platform, instagram_media_id, container_id, public_url, status, published_at, error_json)` ·
`jobs(id, job_key UNIQUE, kind, state, payload_json, attempts, last_error, created_at, updated_at)` — persistent state, idempotency ·
`idempotency_keys(key PRIMARY KEY, request_hash, status, response_json, created_at)` ·
`errors(id, job_id, stage, message, created_at)` · `analytics(id, video_id, platform, metric, value, measured_at)` · `quota_usage(id, provider, metric, used, limit_hint, measured_at)` — limits are hints, never hard-coded as verified quotas.

---

## 5. Telegram approval architecture

**VERIFIED (core.telegram.org/bots/api, Bot API 10.5, 22 Nov 2026):** only two update modes, mutually exclusive: `getUpdates` long polling or webhook. Updates stored server-side **≤24 h only** — a poller down >24 h loses approvals; design must reconcile, not silently recover. `getUpdates` returns earliest 100 unconfirmed updates; confirm via `offset = last update_id + 1`; unconfirmed updates are re-delivered, so idempotency is mandatory. Webhook needs public HTTPS, TLS 1.2+, ports 443/80/88/8443; auth is only `secret_token` → `X-Telegram-Bot-Api-Secret-Token` header. Inline keyboard `callback_data` is **1–64 bytes** — video ID + hash + versions cannot live in the button; the callback carries only a short opaque token, all binding data is looked up server-side. Bots can send videos **up to 50 MB** — binding: a 60 s render at ~5 Mbps ≈ 38 MB, at 8 Mbps ≈ 60 MB, so cap render bitrate (target ≤40 MB) or approval delivery breaks.

| Approach | Persistent host? | Cost | Latency | Verdict |
|---|---|---|---|---|
| Long polling on a persistent host | Yes | $0 only on an existing free VM | Instant | Only fits if Oracle VM is later adopted |
| Webhook | Public HTTPS endpoint needed | $0 host-dependent | Instant | This VM cannot provide it; no free host identified yet |
| **Scheduled polling via GitHub Actions (every 5–15 min)** | No | $0 in Free allowance | Minutes — irrelevant for human approval | **Best fit (recommendation, NOT approved)** |
| workflow_dispatch / repository_dispatch | — | $0 | — | Publish trigger *after* approval is in the DB, never the approval collector (Telegram cannot call GitHub) — VERIFIED, docs.github.com |
| Cloudflare Workers webhook | No | Free 100,000 req/day, 10 ms CPU/invocation (VERIFIED) | Instant | Good later upgrade; cannot long-poll or handle a 40 MB video; handler must be stateless, state in DB |

**Approval binding (all approaches):** one DB row per video (`video_id`, `file_sha256`, `script_version`, `caption_version`, `status='pending'`, single-use `callback_nonce`). On callback: check `from.id == APPROVED_TELEGRAM_USER_ID` → check `callback_query.id`/`update_id` not already processed (unique constraint) → re-read row in a transaction, refuse if not `pending` (duplicate/replay) → re-verify hash + script/caption versions still match send-time values, else **stale-approval rejection** with a fresh review message → only then set `approved` + `decision_id` (the publish idempotency key) and disable buttons via `editMessageReplyMarkup`. Publish re-validates `decision_id` in the DB and inserts `publish_log` under a unique constraint on `decision_id` — blocks double-publishing on duplicate dispatch/restart. Timeout is never approval. Every decision logged with timestamp. Bot restricted to the user's Telegram ID.

---

## 6. Temporary public video storage

Instagram Graph API must GET the video from a public HTTPS URL for the whole processing window. Lifecycle: upload → unauthenticated HEAD/GET to prove public → create container → poll to FINISHED/ERROR → publish → retain 7 days (covers re-publish/retry) → delete via lifecycle rule → log deletion. Never delete before FINISHED; on container ERROR keep the file and alert; never reuse a key for different content.

| Provider | Free tier (VERIFIED) | Card? | Egress | Public URL | Verdict |
|---|---|---|---|---|---|
| **Cloudflare R2** | 10 GB-month Standard, 1M Class A, 10M Class B/mo; $0.015/GB-mo after (r2/pricing, upd. 2026-10-30) | **Yes — checkout/subscription required to enable R2** (r2/get-started; no hard spending cap, alerts only) — flagged vs no-card preference | **Free** | Private by default; public via `pub-<id>.r2.dev` ("non-production", rate-limited, uncached) or custom domain (production) | **Best on price/egress; recommendation, NOT approved.** 10 GB covers 30-day retention even at 5/day (ESTIMATE 3–9 GB) |
| **Backblaze B2** | $6.95/TB/30d; first 10 GB free | No card at signup, but first public bucket requires verified email + payment history, or a small card payment credited to the account (VERIFIED bucket guide) | Free up to 3× avg stored/mo, then $0.01/GB; unlimited via partner CDNs incl. Cloudflare | Public bucket → plain `https://<bucket>.<endpoint>/<file>` | Good co-primary/fallback |
| GitHub Releases | Up to 1,000 assets/release, each <2 GiB, no total-size/bandwidth limit stated (VERIFIED) | No | No limit stated | `releases/download/<tag>/<file>` → redirect to signed `release-assets.githubusercontent.com` | Tempting $0, but **UNKNOWN**: Instagram fetch behaviour + whether CDN use violates GitHub ToS. Test only, do not design around it |
| Google Drive | 15 GB/account shared | No | $0 | Share link is an HTML viewer, not a direct MP4; `uc?export=download` redirects + virus-scan warnings | **Not recommended**; UNKNOWN whether Instagram fetcher accepts it |
| Supabase Storage | 1 GB storage, 5 GB egress/mo; **max file 50 MB on Free** (VERIFIED) | No | 5 GB/mo | Public bucket URL | Poor fit — 50 MB cap + 1 GB storage |
| Cloudinary Free | 25 credits/mo, no card; 1 credit = 1 GB storage OR 1 GB video bandwidth (VERIFIED) | No | From same 25-credit pool | CDN URL | Poor fit at 5/day (ESTIMATE ~9 credits/mo minimum at 7-day retention, exhausted by retries) |

**UNKNOWN (Phase 3 tests):** whether Instagram fetches r2.dev, B2, GitHub Releases or Drive URLs (redirect/signed-URL/content-type behaviour); GitHub ToS on Releases-as-CDN; whether a local Telegram Bot API server raises the 50 MB send limit.

---

## 7. Instagram — output spec, Graph API, policy

### 7.1 Output spec — target (to be validated in Phase 3)
Container MP4 (moov atom at front), H.264, progressive, closed GOP, 4:2:0, yuv420p; 1080×1920, 9:16, 30 fps; AAC 48 kHz, stereo, 128 kbps; duration 30–60 s; file size target ≤40 MB (Telegram limit) and well under 300 MB. **Honesty flag:** the official Reels media-requirements page was NOT retrievable in this session (two Meta docs pages returned HTTP 403 to the text fetcher). The table above is therefore **THIRD-PARTY** (Ayrshare, updated 2026-10-26, claiming to mirror Meta) for: container MP4/MOV, H.264/HEVC, AAC 48 kHz max, duration 3 s–15 min, 23–60 fps, 1080×1920 recommended, 9:16, VBR 25 Mbps max, 1 GB max. **UNKNOWN / conflicting:** H.264 profile/level (no profile found — use High Profile as ESTIMATE); loudness target (none found — test −14/−16 LUFS as ESTIMATE); API file-size cap 300 MB vs 1 GB (CONFLICT); API duration cap 90 s vs 15 min (CONFLICT — irrelevant at 30–60 s); hashtags 5/post (Instagram Help Center, Dec 2025) vs 30 in the API reference (CONFLICT — plan to 5); safe zones (third-party: top 14%, bottom 35%, 6% sides — UNVERIFIED officially).

### 7.2 Graph API publishing — VERIFIED (Meta, opened 2026-12-03)
Sources: developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/permissions (upd. 14 Oct 2026) and …/authentication (upd. 13 Oct 2026).
- **Three setups; Unified Login is Meta's recommended setup for new integrations.** Unified Login and Instagram Login: **no Facebook Page required**; Facebook Login: Page required. (Corrects Phase 1, which assumed a Page is always required.)
- **Account type:** Instagram professional account (Business or Creator) only.
- **Unified Login permissions (VERIFIED):** `instagram_basic` (read profile/media), **`instagram_content_publish`** (publish posts, reels, stories, carousels), plus manage-comments/insights/messages/events, shopping tags, ads/business management. Default config includes basic, manage-messages, manage-comments, content_publish, ads_management, ads_read. Instagram Login uses the `instagram_business_*` names — do not mix setups.
- **App Review / access:** Standard Access is default (test with people who have a role on the app). Advanced Access per permission via App Review + Live mode is needed only to connect clients who do not have a role on the app.
- **Tokens (Unified Login, VERIFIED):** the app receives a **Business Integration System User Access Token (SUAT)** — belongs to the client's business portfolio, not the person, keeps working if that person leaves; expiry is **chosen when the configuration is created**; managed/refreshed via the Business Integration System User Access Token Management API, using the client business ID. Store with business ID, Instagram account IDs, `config_id`. Server-side only. Current API version in examples: **v27.0**.
- **Flow (THIRD-PARTY — official content-publishing page returned 403; consistent across guides quoting Meta, Oct–Nov 2026):** ① `POST /{ig-user-id}/media` with `media_type=REELS`, `video_url` (public HTTPS, Meta fetches with cURL, no auth header, no short-lived signed URL), `caption`, optional `cover_url`/`thumb_offset`/`share_to_feed` → container ID. ② Poll `GET /{container-id}?fields=status_code` until `FINISHED` (values IN_PROGRESS/FINISHED/ERROR/EXPIRED/PUBLISHED; poll once/min, max ~5 min). ③ `POST /{ig-user-id}/media_publish` with `creation_id` → published media ID. **Never publish before FINISHED.** Containers expire after 24 h; max 400 containers/account/rolling 24 h (third-party).
- **Publishing cap — CONFLICT, do not hard-code:** 100/day in one section of Meta's guide, 50/day in another; `GET /{ig-user-id}/content_publishing_limit` reports live `quota_usage`/`quota_total` (reported as currently 50). **Design rule: plan to 50/day, query the live endpoint before publishing.** At 1–5/day this is not a constraint.
- **Classic token lifetimes (THIRD-PARTY, unverified from an opened page):** short-lived ~1 h; long-lived ~60 days; Instagram Login refresh via `grant_type=ig_refresh_token`, only when token is ≥24 h old and still valid; expired tokens cannot be refreshed, re-login only. Facebook Login: long-lived user token (~60 d) → Page token with no expiration date (dies on password change / lost Page role / app removal). Read `expires_in` from every response; do not hard-code 60 days. Basic Display API shut down 4 Dec 2024 — ignore guides referencing it.
- No usage fee for the API itself (third-party; no official pricing page opened — UNKNOWN officially).

### 7.3 Originality / spam / AI labelling — VERIFIED (Meta)
- Meta Newsroom, "Rewarding Original Creators on Facebook", 13 Mar 2026 (opened 2026-12-03): Original = "content filmed or produced directly by a creator or owner". Unoriginal (deprioritised in Feed and Reels): "simply watching along, reacting…, stitching multiple clips together, or narrating what's already on screen — without adding anything meaningful"; "content that is duplicative or involves minor edits to another creator's post", including low-value changes "like adding borders, inserting captions, and changing the reel's speed". Escalation: creators not adding substantial creative value "may see their account deemed **non-recommendable and demonetized**". This announcement is framed for Facebook; Instagram extension to photos/carousels (Apr 2026) is third-party-reported (TechCrunch).
- Meta Help Center, "AI content identification and labeling" (opened 2026-12-03): Meta **may require an AI label** for "a photorealistic image or video, or realistic-sounding audio that was digitally created, modified or altered with AI"; "there may be penalties for realistic AI-generated content shared without a label when it is required". **Implication:** a realistic-sounding AI voiceover is the highest-risk item. Whether the Graph API can set an AI label on an Instagram Reel is **UNKNOWN** (v27.0 added `is_ai_generated` for Facebook Page post edits only, third-party). Phase 3 must test; fallback is manual labelling in the app or avoiding photorealistic AI visuals/voices that trigger the duty.
- **No AI ban:** no official source retrieved bans AI-generated content as such. The rule penalises unoriginal/low-value content, not the tool. A faceless video with an original script, original voiceover, original edit and licensed stock is original by Meta's stated definition; the same template repeated with only the text changed risks looking duplicative — template/voice variation (Phase 4) is a policy mitigation, not just a quality one.
- No numeric spam/post-count threshold was found; 1–5/day is far below the 50/day API cap.

---

## 8. LLM quotas and fallbacks

**VERIFIED (ai.google.dev/gemini-api/docs/pricing and …/rate-limits, 2026-12-03):** Free tier exists — "limited access to certain models", "free input & output tokens", Google AI Studio access; content on the free tier **is used to improve Google's products**. Free of charge (Standard tier): `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`; paid $0.75 in / $3.75 out per 1M tokens through 31 Dec 2026, then $1.50 / $7.50 (Flash); Flash-Lite $0.30 / $2.50. `gemini-4-carbon`/`neon` NOT on free tier. Grounding with Google Search: **not available on free tier**. Rate limits measured in RPM/TPM (input)/RPD, **per project not per API key, RPD resets at midnight Pacific, "specified rate limits are not guaranteed and actual capacity may vary"** — no fixed per-model table is published; exact limits are shown per-project in AI Studio. **UNKNOWN:** exact RPM/TPM/RPD for this project (check AI Studio at build time); whether a card is required for the free tier (pricing page does not state one — label UNKNOWN from official text alone).

**ESTIMATE — calls/tokens:** ~4–5 LLM calls/video (idea batch amortised 0.1 + script 1 + fact-check 1 + caption 1 + dedup embedding 1, +0.5 regeneration allowance). 1/day ≈ 5 calls/day, ~150/mo; 5/day ≈ 25 calls/day, ~750/mo. ~12,000–18,000 tokens/video → ~0.5M tokens/mo at 1/day, ~2.3M/mo at 5/day. Design: batch idea generation (10 ideas/call), cache scripts/topics, use Flash-Lite for caption/dedup, Gemini primary with Groq `gpt-oss-20b` automatic fallback on 429, log quota usage per call. Never design around a specific Gemini RPD number.

**Fallbacks:** Groq free (VERIFIED via Groq docs/search): gpt-oss-120b/20b, qwen3.8-27b — 30 RPM, 1,000 RPD, 8,000 TPM, 200,000 TPD, per organisation. OpenRouter `:free` models: $0/token, 20 RPM, 50 RPD if <$10 credits ever purchased / 1,000 RPD once ≥$10 purchased (that $10 is a one-off cost trigger — flag for zero-cost decision); roster rotates. Local models (Ollama/Gemma): UNKNOWN, untested on this CPU-only VM for Arabic quality/speed — Phase 3 test only.

---

## 9. Voice, subtitles, media, music

**TTS — see §2 table.** Edge TTS: $0, no key, Egyptian voices, word-level `WordBoundary` timestamps. **Reliability risk, VERIFIED as unofficial:** community reverse-engineering of Microsoft Edge's Read Aloud websocket, not a Microsoft product/API; no SLA; the library author warns against mission-critical use; Microsoft changed auth in 2024, breaking dependents for weeks. **Use only with an official fallback (Azure F0) and retries; never the sole dependency.** Azure F0: **VERIFIED** 0.5M neural TTS chars/mo free, 5 audio hours/mo STT; F0 refuses requests when exhausted (no paid overage on F0 — third-party). Google Cloud TTS: **VERIFIED** Chirp 3 HD / Neural2 1M chars/mo free, WaveNet/Standard 4M/mo — but **"you must enable billing … and will be automatically charged if your usage exceeds"** — hidden billing risk, needs a hard cap. ElevenLabs Free: ruled out (see §2). Gemini TTS: **VERIFIED** "Free usage limit: Not available" — paid only.
**ESTIMATE — TTS volume:** 30–60 s Arabic ≈ 600–900 chars/video (~700 avg). 1/day ≈ 21,000 chars/mo; 5/day ≈ 105,000/mo — fits Google 1M and Azure 500k; fails ElevenLabs free (10k).

**Subtitles:** Whisper is NOT needed if TTS supplies word timings (Edge/Azure do). Whisper (open source, MIT, 99 languages incl. Arabic) via `faster-whisper` is the fallback/verification path; local CPU cost $0. Groq hosted Whisper **VERIFIED**: $0.04/hr (turbo), free tier 20 RPM / 2,000 RPD / 28,800 audio-sec/day. Community Arabic fine-tunes exist — claims unverified, Phase 3 must benchmark on Egyptian-dialect clips.

**Stock media:** Pexels API **VERIFIED** (pexels.com/api/documentation, 2026-12-03): free, key in `Authorization` header, 200 req/hour and 20,000 req/month by default; guidelines require a prominent Pexels link on every API use. **BLOCKER — VERIFIED via Pexels help centre: "New API key issuance is currently paused"** (still paused 1 Dec 2026, no reopening date; existing keys keep working). **Consequence: Pexels cannot be the primary stock source for a new project today unless the user already holds a key.** Pixabay API: **NOT directly verified today** (docs page blocked by policy in this session) — third-party summaries (Oct–Nov 2026): free, 100 req/60 s, cache 24 h, max 500 results/query, download to own server (no permanent hotlinking), show Pixabay as source on search results; licence free commercial/non-commercial, no attribution required, modifications allowed. **Pixabay is the usable Day-1 stock API, subject to Phase 3 re-verification.** ESTIMATE stock volume: ~10 API calls/video → 300/mo at 1/day, 1,500/mo at 5/day.

**Music:** Pixabay Music (Content License: free, commercial, no attribution; Content-ID risk — some tracks are registered with YouTube Content ID, use only tracks **without** the shield icon, store track URL + licence certificate per video); FMA (VERIFIED licence guide: CC BY/CC0 only — no NC, no ND, no FMA-Limited); YouTube Audio Library (VERIFIED copyright-safe for YouTube, will not be claimed through Content ID — but **UNKNOWN whether the licence covers Instagram Reels**; use for Shorts only until checked); Uppbeat Free ruled out (3 downloads + 1/mo).

---

## 10. Content verification sources (never model memory for Quran/hadith)

**Hard rule:** the LLM may only propose a topic/reference (e.g. `2:255`); verse/hadith wording is retrieved verbatim from a trusted structured source, stored with its exact reference, and compared character-for-character before rendering. Mismatch or failed retrieval → "needs review" / halted, never auto-published. Same for economics: every figure needs source URL + retrieval date + data date.

| Need | Primary (VERIFIED) | Fallback |
|---|---|---|
| Quran text | **Tanzil** — CC BY 3.0, verbatim copies allowed, changing text not allowed, attribution + link required; Uthmani + Simple, txt/XML/SQL; download once, pin version, serve locally (tanzil.net/pub/download/v1.0, opened 2026-12-03) | **AlQuran Cloud API** — all GET, JSON, no key, no signup; default `quran-uthmani`; `GET /v1/ayah/{surah:ayah}/{edition}`; 114 surahs / 6,236 ayahs. Rate limit UNKNOWN (not published) |
| Hadith + grading | **sunnah.com API** — VERIFIED at sunnah.com/developers; key required, obtained by **manual approval via a GitHub Issue**; data carries `grades: [{graded_by, grade}]`, collection/book/number, Arabic+English. Approval time and per-key limits UNKNOWN — request early in Phase 3 | **fawazahmed0/hadith-api** — VERIFIED (GitHub, The Unlicense, public domain), no key, no stated limits, static JSON via jsDelivr; Bukhari/Muslim entries have an **empty `grades` array** (Sahih by collection inclusion — record explicitly) |
| Economics (structural) | **World Bank Indicators API v2** — VERIFIED official docs; `api.worldbank.org/v2`, GET, **no key, no signup**, `format=json`, e.g. `NY.GDP.MKTP.CD`; response carries `date/value/unit/lastupdated`. Rate limit UNKNOWN. Limitation: annual series, months–years lag — not for daily market news | **IMF SDMX** — current `api.imf.org/external/sdmx/2.1`, no key for open flows incl. WEO; legacy `dataservices.imf.org` is **dead (NXDOMAIN since Nov 2025)**. WEO is largely forecast — label projections + vintage |
| General facts | **Wikidata** — VERIFIED, CC0, free public APIs, follow User-Agent/maxlag/429 policies | Wikipedia as finding aid only — record the primary source it cites; flag unverifiable claims |

**Grade policy:** publish only Sahih/Hasan by a named grader (or Sahih by Bukhari/Muslim inclusion). Da'if/Mawdu' never presented as authentic. Allowlist collections only (Bukhari, Muslim, Abu Dawud, Tirmidhi, Nasa'i, Ibn Majah, Muwatta Malik). No fatwas/rulings. **Dorar (dorar.net): NO official public API — UNKNOWN** (unofficial wrapper only; manual human cross-check only). **IslamWeb: no API found.** **FRED: avoid** — VERIFIED terms forbid storing/caching/archiving FRED content and forbid using the API to develop/train AI/ML systems (LLMs included); storing a FRED value in SQLite would conflict. Daily market/FX prices and central-bank APIs (e.g. CBE/CAPMAS): **UNKNOWN — no licensed, dated source verified; Phase 3 item.** Quran.com v4: free/no-auth but transitioning to an OAuth2 API — longevity UNKNOWN.

---

## 11. Security and reliability

- **Secrets:** GitHub Secrets **VERIFIED** (official docs): Libsodium sealed-box, repo/environment/organisation levels, injected only via `${{ secrets.NAME }}`, auto-redacted from logs (best-effort, not guaranteed), ≤100 repo / ≤100 env / ≤1,000 org secrets, not passed to fork-PR workflows. Never push credentials to any repo, even private. Design: local `.env` (git-ignored) + committed `.env.example`; CI = environment secrets for publish tokens; pin third-party Actions to commit SHA; rotate immediately if a secret ever enters git history.
- **Telegram:** bot token = password (secret store only). Approval handler checks `from.id == APPROVED_TELEGRAM_USER_ID` before any state change. Webhook `secret_token` verified via header if webhook is ever used.
- **Instagram tokens:** read `expires_in` from every response, never hard-code 60 days; refresh only when ≥24 h old and still valid; expired tokens cannot be refreshed — re-login only. **UNKNOWN:** how a refreshed token writes back into GitHub Secrets automatically (needs a PAT with secrets:write or a manual step).
- **Duplicate-publish prevention:** publish key `publish:{video_id}:{sha256[:12]}`; check `publish_log` for an existing `instagram_media_id` first; `decision_id` unique constraint; idempotency table with `INSERT … ON CONFLICT DO NOTHING` under `BEGIN IMMEDIATE` (Stripe pattern, VERIFIED docs pattern); approval valid only for `(video_id, video_sha256, script_version, caption_version)`.
- **Idempotent jobs:** every job has a `job_key`; reruns resume from DB state, never duplicate work or posts; retries with exponential backoff; Telegram `update_id`/`callback_query.id` deduplicated.
- **Audit logging:** structured logs (JSON) per stage; every approval/publish decision with timestamp, actor ID, and versions; errors table.
- **Failure alerts:** Telegram error notifications to the user (same bot, allowlisted ID only); daily health check job (quota, disk, token expiry, pending approvals older than 24 h).
- **Backup and recovery (§13):** daily `VACUUM INTO` snapshot + `PRAGMA integrity_check` on the copy; 7 daily + 4 weekly retention; restore-tested; config + schema in Git; media re-downloadable from providers (licence records in DB, not in the media files alone).

---

## 12. Cost estimates — VERIFIED / ESTIMATE per line

All $0 lines are VERIFIED free tiers where cited; all usage numbers are ESTIMATE with stated assumptions. No card is required for the recommended $0 path **except** Cloudflare R2 (card/subscription required to enable — flagged decision) and Oracle (card for identity verification — only if adopted later).

**GitHub Actions minutes (ESTIMATE, from §3 — per-run = processing 5/10/15 min + setup 2/3/4 min):**

| Videos/day | Low (7 min/run) | Mid (13 min/run) | High (19 min/run) | Mid cost @ $0.006/min |
|---|---|---|---|---|
| 1 | 210 min/mo | 390 | 570 | $2.34 of $12 |
| 2 | 420 | 780 | 1,140 | $4.68 |
| 3 | 630 | 1,170 | 1,710 | $7.02 |
| 5 | 1,050 | 1,950 | 2,850 | $11.70 |

With +20% retry contingency, mid at 5/day = 2,340 min = $14.04 (**$2.04 over** the $12 allowance on a private repo). **Benchmark note (ESTIMATE, measured 2026-12-03):** a production-like 15 s render took 12.1 s on this VM, so a 45 s render is ~36 s of FFmpeg time; the 7–19 min/run range is therefore dominated by setup, TTS, Whisper, downloads and API waits, not rendering. The mid/high scenarios are the safe planning numbers until Phase 3 measures a real end-to-end run on the actual runner. **Public repo: $0 at all volumes** (standard runners free/unlimited — VERIFIED), at the price of public workflow code/config and the 60-day inactivity rule. **Storage (ESTIMATE):** a 60 s video at ~5–8 Mbps ≈ 37–60 MB; at 1/day with 90-day artifact retention ≈ 1.1–1.8 GB — exceeds the 500 MB artifact allowance, so videos must NOT be stored as artifacts (retention-days: 1 or none; move to R2 and delete).

**Monthly cost table (1 video/day → 5/day):**

| Line | 1/day | 5/day | Label / source |
|---|---|---|---|
| GitHub Actions (private repo, mid) | $2.34 of $12 included | $11.70 of $12 included | ESTIMATE (§3); VERIFIED $12 allowance |
| GitHub Actions (public repo) | $0 | $0 | VERIFIED |
| Gemini API (Flash-Lite/Flash free tier) | $0 | $0 | VERIFIED free tier; binding limit is unpublished RPD — UNKNOWN |
| Groq fallback | $0 | $0 | VERIFIED free limits (30 RPM / 1,000 RPD) |
| Edge TTS | $0 | $0 | $0, no key; unofficial — reliability risk, see §9 |
| Azure Speech F0 fallback | $0 | $0 | VERIFIED 500k chars/mo free |
| Pixabay API | $0 | $0 | Third-party summary — re-verify in Phase 3 |
| Pexels API | $0 if key exists; **unavailable for new keys** | same | VERIFIED key issuance paused |
| Cloudflare R2 (10 GB free, egress free) | $0 | $0 | VERIFIED pricing; **card required to enable — decision needed** |
| Backblaze B2 (first 10 GB free) | $0 | $0 | VERIFIED; public bucket needs payment history/card payment — decision needed |
| Turso | $0 | $0 | VERIFIED no card; overages block instead of billing |
| Neon (fallback DB) | $0 | $0 | VERIFIED no card |
| Telegram Bot API | $0 | $0 | VERIFIED (Bot API is free; no pricing page opened — no fee documented) |
| Instagram Graph API | $0 | $0 | Third-party; no official pricing page opened — UNKNOWN officially |
| **Total, recommended $0 path (public repo + R2)** | **$0** | **$0** | ESTIMATE — contingent on the R2 card decision and Gemini RPD holding |
| **Total, private repo, 5/day, mid + retries** | — | **~$2.04 overage risk** | ESTIMATE — or usage blocked with no payment method on file |

**Hidden-cost flags:** R2 requires a card/subscription to enable (no hard spending cap, alerts only); Google Cloud TTS auto-charges on overage if billing is enabled (avoid as primary); GitHub overage bills only if a payment method is on file — with a $0 spending limit, usage is blocked instead; Oracle requires a card for identity verification and its Always Free figures are third-party-corroborated, not verified from Oracle's own page in this session (the official free-tier page opened 2026-12-03 confirms the $300/30-day trial and card-for-identity-verification, but does not list OCPU numbers on that page).

---

## 13. Risk register

| # | Risk | Likelihood / Impact | Mitigation in design |
|---|---|---|---|
| T1 | Gemini free-tier RPD blocks 5/day | Med / High | Flash-Lite for cheap calls, batching, caching, Groq fallback on 429, quota logging, never hard-code RPD |
| T2 | GitHub scheduled run delayed/dropped | Med / Med | Off-hour minute, idempotent reruns, `workflow_dispatch` manual trigger, daily health check |
| T3 | GitHub private-repo allowance exceeded at 5/day | Med / Med | Public repo option, timeout-minutes, caching, $0 spending limit, scale only after measurement |
| T4 | Ephemeral VM loses in-flight work | High / Med | DB checkpoints, idempotent jobs, no state in process memory |
| T5 | R2/B2 Instagram fetch fails (redirect/signed URL) | Med / High | Phase 3 fetch test against a real container; B2 fallback; keep file until FINISHED |
| T6 | Telegram poller down >24 h loses updates | Low / High | Reconciliation job (re-read DB pending list, re-send review); never treat silence as approval |
| T7 | Edge TTS breaks (unofficial, auth change) | Med / High | Azure F0 fallback, retries, word-timing abstraction so engines swap |
| T8 | Pexels key unavailable | **Realised** / Med | Pixabay primary; manual stock download as fallback |
| L1 | Copyright — unlicensed music/stock | Med / High | Licence record per asset in DB; allowlist sources only; no YouTube Audio Library on Reels until verified |
| L2 | Instagram originality deprioritisation | Med / High | Original scripts, template/voice rotation, varied visuals; no template-only text swaps (Phase 4 rule) |
| L3 | AI-label duty for realistic AI voice | Med / Med | Test API label field in Phase 3; manual labelling fallback; avoid photorealistic AI visuals |
| L4 | GitHub Releases as CDN violates ToS | Low / Med | Test only; R2/B2 are the designed hosts |
| L5 | FRED terms conflict | Low / Med | Avoid FRED; World Bank/IMF as economic sources |
| C1 | Quran/hadith text wrong (model memory) | High impact | Verbatim retrieval + exact comparison; mismatch → halt; allowlist collections; grading policy (§10) |
| C2 | Economic figure wrong / stale / prediction | High impact | Dated reputable source + data date on screen; no investment advice, no price predictions; disclaimer |
| C3 | Unverifiable general claim published | Med / Med | At least one reliable source per claim; unverifiable → needs-review queue |
| Q1 | Turso terms change (joined Supabase Oct 2026) | Low / Med | Portable SQL; Neon drop-in fallback; nightly exports |
| Q2 | Oracle Always Free reclaimed / capacity | Med / Low | Oracle is a later option only; no dependency in the recommended path |
| P1 | Instagram publishing cap (50 vs 100) | Low / Low | Query live quota endpoint; 1–5/day far below either |
| P2 | Token expiry (60-day, refresh rules) | Med / Med | Expiry monitoring, refresh ≥24 h before expiry, re-login runbook |

---

## 14. Testing and validation plan (Phase 3 tests)

1. **Render:** production-like 45 s video per template; ffprobe spec check (1080×1920, H.264, AAC 48 kHz, ≤40 MB); loudness measurement; render-time measurement on the actual GitHub runner (public and private).
2. **Arabic rendering (Phase 3.5):** RTL, connected letters, ligatures, punctuation placement, mixed Arabic/English, subtitle safe zones (top 14% / bottom 35% / 6% sides as a test hypothesis, verified visually on a real Reel); frames inspected, not just ffprobe.
3. **Telegram approval:** approve / reject / request-edit; double-click (duplicate callback), replayed callback, restart mid-approval, stale approval after script/caption/video change, poller down >24 h reconciliation.
4. **Storage + Instagram fetch:** upload to R2 (r2.dev) and B2, unauthenticated HEAD/GET, create a real container on a test account, poll to FINISHED, publish to a test account; confirm r2.dev vs custom domain behaviour.
5. **Publishing:** test publish to a test account; container ERROR handling; quota endpoint query; token refresh; expired-token re-login.
6. **Error handling:** API failure, network loss, bad media, expired token, Gemini 429 (fallback to Groq), Edge TTS failure (fallback to Azure).
7. **Dedup:** duplicate topic (exact + paraphrase) rejected; semantic similarity threshold tested.
8. **Scheduled run:** daily trigger end-to-end; delayed/dropped run recovery.
9. **Restart/crash:** kill mid-render, mid-approval, mid-publish — no lost videos, no duplicate posts, DB consistent.
10. **Backup/restore:** restore a `VACUUM INTO` snapshot to a fresh DB, `integrity_check`, resume a job.
11. **Quota:** Gemini RPD check in AI Studio; Turso/Neon limits; GitHub allowance on the actual account (plan, public vs private, payment method, spending limit).
12. **Content verification:** Quran verse exact-match test (Tanzil vs AlQuran Cloud cross-check); hadith grading test (sunnah.com vs fallback); World Bank figure retrieval with data date.

---

## 15. Backup and recovery design
- **DB:** daily `VACUUM INTO` timestamped snapshot + `PRAGMA integrity_check` on the copy; 7 daily + 4 weekly retention; snapshots to R2/B2; restore procedure tested (see §14.10); never copy a live DB file.
- **Config + schema + code:** Git (public or private repo per the user's decision); `.env` never committed; `.env.example` committed.
- **Media:** stock/music re-downloadable from providers; licence records in DB; rendered videos retained 7 days on R2, then deleted; published videos are on Instagram.
- **Secrets:** GitHub Secrets (environment-level); local `.env` backed up by the user outside the repo; rotation runbook if a secret ever enters git history.
- **Recovery:** new runner/VM → checkout repo → restore latest DB snapshot → resume jobs from `jobs` table state → re-verify pending approvals (never assume an approval survived a crash; re-send review if the video hash changed).

---

## 16. Decisions needed from the user (do NOT decide for me)

| # | Decision | When needed | Options |
|---|---|---|---|
| D1 | Hosting / scheduler | **Now (Phase 2 checkpoint)** | (a) Hybrid — this VM dev + GitHub Actions production [recommended, NOT approved] · (b) GitHub Actions only · (c) Oracle Always Free VM as main host (needs card verification + account creation) |
| D2 | GitHub repo visibility | Phase 3 setup | Public ($0 unlimited runner minutes, public code) vs Private ($12/mo allowance, 5/day marginal) |
| D3 | Temporary video host + card decision | Phase 3 test | R2 (card required to enable) vs B2 (payment history/card for public bucket) vs test Releases only |
| D4 | Database | Phase 3 setup | Turso (recommended) vs Neon vs Supabase |
| D5 | Orchestrator | Phase 3 setup | Python + scheduler (recommended) vs n8n self-hosted (defer) vs Make (ruled out for video) |
| D6 | LLM primary + fallback acceptance | Phase 3 setup | Gemini free (primary) + Groq fallback (recommended) |
| D7 | TTS primary + fallback acceptance | Phase 3 setup | Edge TTS + Azure F0 fallback (recommended) |
| D8 | Instagram setup path | Phase 7 | Unified Login (recommended, no Page) vs Instagram Login vs Facebook Login (Page required) |
| D9 | Pexels | Phase 3 | Do you already hold a Pexels API key? (New issuance paused — if no, Pixabay primary stands) |

## 17. Credentials / IDs eventually needed (list only — NOT requested now)

| Item | Phase | Notes |
|---|---|---|
| GitHub account + repo (public/private per D2) | 3 | Spending limit / payment method decision |
| Gemini API key (AI Studio) | 3 | Free tier; check per-project limits in AI Studio |
| Groq API key (fallback) | 3 | Free tier |
| Pixabay API key | 3 | Free; re-verify terms |
| Pexels API key (only if held) | 3 | New issuance paused |
| Azure Speech key (F0) | 3 | Free tier, no overage on F0 |
| Cloudflare account + R2 (card to enable) | 3/7 | Per D3 |
| Backblaze B2 account | 3/7 | Per D3 |
| Turso / Neon account | 3 | Free, no card |
| Telegram bot token + your Telegram user ID | 6 | BotFather; token is a password |
| Instagram Professional (Business/Creator) account | 7 | Personal will not work |
| Meta developer account + Meta app (App ID, App Secret) + login config (`config_id`) | 7 | Unified Login; App Secret server-side only |
| Instagram Account ID (numeric) | 7 | From assigned-accounts endpoint |
| Facebook Page + Page ID — Facebook Login path only | 7 | Only if that path is chosen |
| sunnah.com API key | 3 (request early) | Manual approval via GitHub Issue; time UNKNOWN |

## 18. Implementation roadmap (after approval)
1. **Phase 3** — project scaffold, Git repo, config system, DB + Turso, Python modules, dry-run mode, unit tests. Request sunnah.com key early (approval time UNKNOWN).
2. **Phase 3.5** — Arabic rendering test (RTL, shaping, mixed text, safe zones) with visual inspection.
3. **Phase 4** — production engine: templates, voice styles, rotation rules, music ducking, loudness, variety batch test.
4. **Phase 5** — content verification: Tanzil/AlQuran Cloud, sunnah.com/fallback, World Bank/IMF, needs-review queue.
5. **Phase 6** — Telegram approval: polling, binding, stale/duplicate tests.
6. **Phase 7** — R2/B2 fetch test, Instagram container test, test-account publish.
7. **Phase 8** — monitoring, alerts, health checks, quota/disk monitoring.
8. **Phase 9** — full test suite (§14), then 1/day live, scale 1→2→3→5 only with approval at each step.

---

## 19. Options table (summary) + Muse recommendation (NOT approved)
**Recommended, NOT approved:** Python core + Muse cron (dev) + GitHub Actions (production, public repo if acceptable, else private with limits) + Gemini (Groq fallback) + Edge TTS (Azure F0 fallback) + Pixabay + Turso + R2 (B2 fallback) + Telegram scheduled polling + Instagram Unified Login. **Estimated cost: $0/month at 1–5/day** on the public-repo path (ESTIMATE, contingent on D3 card decision and Gemini RPD holding); ~$2/mo overage risk at 5/day on a private repo at mid usage + retries. Every option above remains a choice for the user; nothing here is decided.

## 20. UNKNOWN list (consolidated)
1. Exact Gemini RPM/TPM/RPD for the actual project (AI Studio only). 2. Instagram official Reels spec (profile/level, loudness, file-size cap 300 MB vs 1 GB, duration cap, safe zones, hashtag limit 5 vs 30, publishing cap 50 vs 100) — official pages returned 403 in this session. 3. Whether Instagram fetches r2.dev / B2 / Releases / Drive URLs. 4. GitHub ToS on Releases-as-CDN. 5. Whether the Graph API can set an AI label on a Reel. 6. Classic long-lived token refresh mechanics (unverified from an opened official page). 7. How a refreshed Instagram token writes back into GitHub Secrets automatically. 8. Pixabay API docs/licence (fetch blocked 2026-12-03) and whether a key needs a card. 9. Pexels key-issuance reopening date. 10. sunnah.com key approval time/limits; undocumented rate limits (AlQuran Cloud, World Bank, IMF, Wikidata). 11. Dorar/IslamWeb APIs (none found). 12. Daily market-price / CBE-CAPMAS source. 13. Muse cron max run duration / concurrency / quota; whether a 10–20 min render in one cron run is safe. 14. GitHub minute-rounding rules; the user's actual GitHub plan/allowance/payment method. 15. n8n Pro execution count (10,000 vs 25,000 — conflicting n8n pages). 16. Azure paid TTS price from the official page (rendered as `$‑` on 2026-12-03). 17. YouTube Audio Library licence coverage for Reels. 18. Local-model Arabic quality/CPU speed. 19. Telegram webhook retry timing; local Bot API server 50 MB limit question. 20. Turso free-tier numbers as displayed at build time (page extract did not render the Free row); Turso terms after the Supabase acquisition.

## 21. Discrepancies found against the Phase 1 report
1. **Oracle 4 OCPU/24 GB → 2 OCPU/12 GB.** Corrected in Phase 1 (Dec 3, third-party corroborated). Oracle's own free-tier page opened 2026-12-03 confirms the $300/30-day trial and card-for-identity-verification, but does not list OCPU numbers on that page — the 2/12 figure remains third-party-corroborated, NOT VERIFIED from Oracle's own page.
2. **GitHub "2,000 minutes" is a monetary equivalence, not a quota.** $12 ÷ $0.006/min on a private Linux 2-core runner; public runners are free/unlimited.
3. **"Muse runtime cron is the reliable scheduler" — overstated.** Docs describe loose timing, polling, and failures that may be silent outside `cron.runs`. Usable daily trigger, not a precise/always-on scheduler.
4. **Facebook Page is NOT always required for Instagram publishing.** Only for the Facebook Login setup; Unified Login (Meta's recommended new setup) and Instagram Login do not require one.
5. **Pexels is not a usable Day-1 primary source.** New API key issuance is paused (VERIFIED) — Phase 1 assumed Pexels was available.
6. **Gemini limits are not a fixed table.** Google publishes no per-model RPM/RPD table; limits are per-project in AI Studio. Phase 1's 5–15 RPM / 20–500 RPD figures are third-party ranges, not verified.
7. **Phase 1's 150–300 min/month at 1/day excluded setup overhead and retries.** Corrected range with overhead: 210–570 min/month (low–high).
8. **Instagram details Phase 1 did not flag:** AI-label duty for realistic AI voiceover; hashtag limit conflict (5 vs 30); publishing cap conflict (50 vs 100); API file-size conflict (300 MB vs 1 GB); Unified Login / System User Token model.
9. **Runner specs were not in Phase 1:** public ubuntu-latest 4 CPU/16 GB, private 2 CPU/8 GB — the Phase 1 VM is a better proxy for the public runner.
10. **Phase 1 Arabic test used MarginV 180 (low placement); Reels safe zones are still untested** — carried into Phase 3.5.

## Sources (retrieved 2026-12-03)
- GitHub: docs.github.com/billing/concepts/product-billing/github-actions · /en/actions/reference/limits · /en/actions/reference/runners/github-hosted-runners
- n8n: n8n.io/pricing · Make: make.com/pricing
- Muse scheduling: ~/docs/scheduling-and-watching.md · ~/docs/chat/scheduling-and-watching.md
- Telegram: core.telegram.org/bots/api · Cloudflare: developers.cloudflare.com/r2/pricing, /r2/get-started, /workers/platform/pricing · Backblaze: backblaze.com/cloud-storage/pricing · Supabase: supabase.com/pricing · Turso: turso.tech/pricing · Neon: neon.com/pricing · SQLite: sqlite.org/howtocorrupt.html, /lang_vacuum.html
- Meta: developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/permissions · …/authentication · about.fb.com/news/2026/03/rewarding-original-creators-on-facebook · meta.com/help/artificial-intelligence/1783222608822690
- Gemini: ai.google.dev/gemini-api/docs/pricing · …/rate-limits · Groq: console.groq.com/docs/rate-limits · OpenRouter: openrouter.ai/docs/faq
- TTS: cloud.google.com/text-to-speech/pricing · azure.microsoft.com/en-us/pricing/details/cognitive-services/speech-services
- Stock: pexels.com/api/documentation · help.pexels.com (key issuance paused) · Music: support.google.com/youtube/answer/3376882 · freemusicarchive.org/index.php/License_Guide
- Quran: tanzil.net/pub/download/v1.0 · legacy.alquran.cloud/api · Hadith: sunnah.com/developers · github.com/fawazahmed0/hadith-api · Economics: datahelpdesk.worldbank.org (API indicator queries) · api.imf.org/external/sdmx/2.1 · Wikidata: wikidata.org/wiki/Wikidata:Data_access
- Oracle: oracle.com/cloud/free (opened 2026-12-03; confirms trial + card-for-identity, no OCPU numbers on that page)
