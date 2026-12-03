# Phase 2 — Design Input: Content Verification Sources + Security / Reliability
Retrieval date: 2026-12-03. All claims labelled VERIFIED / ESTIMATE / UNKNOWN.
Investigation only — no accounts created, no credentials handled, nothing installed.

## 0. HARD RULE (design requirement)
**NEVER rely on model memory for Quran or hadith text.** Every Quran verse and every hadith shown, spoken, or subtitled must be retrieved verbatim from a trusted structured source below, stored with its exact reference (surah:ayah / collection+book+number+grading), and compared character-for-character with the retrieved text before rendering. If retrieval fails or the text does not match exactly, the video goes to "needs review" / is halted — never auto-published. The LLM may only propose a *topic / reference* (e.g. "2:255"), never the verse/hadith wording itself. Same rule for numbers: every economic figure must carry source URL + retrieval date + data date.

---

## 1. Quran text — structured sources

### 1.1 Tanzil (RECOMMENDED as the local canonical copy)
- VERIFIED: Tanzil distributes the Quran text under **Creative Commons Attribution 3.0**. Terms on the download page: "Permission is granted to copy and distribute verbatim copies of this text, but CHANGING IT IS NOT ALLOWED. This quran text can be used in any website or application, provided its source (Tanzil.net) is clearly indicated, and a link is made to http://tanzil.net … This copyright notice shall be included in all verbatim copies."
  - Source: https://tanzil.net/pub/download/v1.0/ (opened 2026-12-03)
  - Also: https://tanzil.ca/docs/Text_License
- VERIFIED: Download offers Uthmani (Medina Mushaf) and Simple/Imlaaei variants, txt / txt-2 (with verse numbers) / XML / SQL, with options for pause marks, sajdah signs, rub-el-hizb signs, superscript alefs.
- Design implication: **download the Tanzil Uthmani file once, pin the version, store it locally (in the repo or as a versioned data file, with the copyright notice), and serve all Quran text from that local copy.** This removes a runtime API dependency and a rate-limit risk, and makes exact-match verification deterministic. Check https://tanzil.net/updates/ for updates; do not silently re-download a different version.
- UNKNOWN: No published rate limit for the download page was found; it is a one-off download, not a per-video API call, so this is not a blocker.

### 1.2 AlQuran Cloud API (RECOMMENDED as live API / cross-check)
- VERIFIED: Official docs at https://legacy.alquran.cloud/api (opened 2026-12-03). All endpoints are HTTP GET, return JSON. Base domains: https://api.alquran.cloud, https://alquran.api.islamic.network, https://alquran.api.alislam.ru
- VERIFIED: Default edition when none is specified is `quran-uthmani` (Arabic text). Endpoints:
  - `GET /v1/ayah/{reference}/{edition}` — reference is global ayah number (1–6236) or `surah:ayah` (e.g. `2:255`)
  - `GET /v1/surah/{surah}/{edition}`, `GET /v1/quran/{edition}`, `GET /v1/juz/{juz}/{edition}`, `/manzil`, `/ruku`, `/hizbQuarter`, `/page`, `/sajda`, `/meta`, `/edition`, `/search/{keyword}/{surah}/{edition}`
  - 114 surahs, 6,236 ayahs.
- VERIFIED: No API key / no signup is stated in the docs (no auth parameter in any endpoint). Free.
- UNKNOWN: No official rate-limit number is published in the docs. A third-party directory claims ~10 req/s per IP with 429 on excess — treat as UNVERIFIED, do not hard-code. Design: cache aggressively, fetch once per ayah, retry with backoff on 429.
- Design implication: use as (a) primary live fetch if the local Tanzil copy is not yet in place, and (b) independent cross-check: fetch the same ayah from AlQuran Cloud and require byte-identical text to the local Tanzil copy (after normalising only the documented Tanzil options, e.g. pause marks). Any mismatch = needs-review.

### 1.3 Quran.com / Quran Foundation API (USEFUL, but auth transition in progress)
- VERIFIED: Legacy v4 API `https://api.quran.com/api/v4` — free, no auth, widely used; endpoints `/verses/by_key/{verse_key}` (e.g. `2:255`), `/verses/by_chapter/{n}`, `/chapters`; verse fields include `text_uthmani`, `text_uthmani_simple`, `text_imlaei`, `juz_number`, `page_number`, word-by-word data.
  - Source: https://api-docs.quran.com/docs/content_apis_versioned/4.0.0/verses-by-verse-key/ and the Noor research note https://github.com/Noor-mobile-quran/noor-mobile/blob/HEAD/research/noor-web-archive/quran-api-research.md (2026-03-25)
- VERIFIED: The newer Quran Foundation API (https://api-docs.quran.foundation/) requires OAuth2 client-credentials flow (`x-auth-token`, `x-client-id`), token validity 1 hour, scope `content`.
- UNKNOWN: Whether legacy v4 will keep working, and its rate limits — the research note says "no documented rate limits" and "still operational but transitioning". Do NOT make v4 the sole source.
- Design implication: optional third cross-check only; prefer Tanzil local + AlQuran Cloud.

---

## 2. Hadith with grading

### 2.1 sunnah.com official API (BEST provenance, but gated)
- VERIFIED: sunnah.com Developers page (https://sunnah.com/developers): "Our API offers access to a portion of our data… You will need an API key to access this data; you can create an issue on our GitHub repo to request one. You may also request an offline dump … (not available yet)."
- VERIFIED: Access is by **manual approval workflow** — request via GitHub Issue using the template in sunnah-com/api, admin provisions a key via AWS API Gateway (`X-API-Key` header), usage-plan rate limiting. Spec: https://github.com/sunnah-com/api/blob/b12e6360/spec.v1.yml
- VERIFIED: The API data model carries grading: `grades` as `[{graded_by, grade}]` (e.g. Al-Albani / Sahih), plus collection, bookNumber, chapter, hadithNumber, Arabic + English text. Source: https://docs.islamic.app/api-reference/hadith-hadiths and DeepWiki serialisation notes for sunnah-com/api.
- UNKNOWN: Turnaround time for key approval, exact rate limits per key, and whether the key will be granted for this use case. This is a Phase 3 action: request the key early; do not schedule religious videos that depend on it until granted.
- Design implication: **primary hadith source once the key exists.** Store: collection, book, hadith number, Arabic text verbatim, `grades[]` with grader name, sunnah.com URL/URN, retrieval date.

### 2.2 fawazahmed0/hadith-api (BEST free, keyless fallback — with caveats)
- VERIFIED: https://github.com/fawazahmed0/hadith-api — "Free Hadith API Service with Multiple Languages and Multiple Grades", **The Unlicense (public domain)**, no key, no stated rate limits, served as static JSON via jsDelivr CDN: `https://cdn.jsdelivr.net/gh/fawazahmed0/hadith-api@1/editions/{edition}/{hadithNo}.json`, plus `/editions`, `/info`, `/editions/{edition}/sections/{n}`.
- VERIFIED: Covers the six books + Muwatta Malik etc. in multiple languages; grades included for the Sunan (multiple graders). Caveat found in a downstream provenance note: **Bukhari and Muslim entries have an empty `grades` array** in this dataset — they are Sahih by inclusion in the collection, not by a per-hadith grade field. Design must handle that explicitly (record "Sahih by collection inclusion", do not invent a grader).
- VERIFIED (caution): The README itself warns to include a fallback mechanism (jsDelivr/GitHub availability). Downstream notes also flag that translations are aggregated from third-party sites of unclear individual copyright — the *Arabic* text + grading metadata are the safe part to rely on; treat English translation provenance as UNKNOWN per edition.
- Design implication: **keyless fallback / grading cross-check.** Pin the tag (`@1`), download the needed editions once and store locally with version, cross-check every hadith against sunnah.com when the key is available; if the two disagree on number/text/grade, needs-review.

### 2.3 Dorar (dorar.net) — grading authority, NO official public API
- UNKNOWN: No official public API / terms page for programmatic use was found on dorar.net in this investigation.
- VERIFIED (third-party): A Dart package `dorar_hadith` (https://pub.dev/packages/dorar_hadith) wraps Dorar's site/API endpoints for search, grading filters, sharh, categories — it is an **unofficial wrapper around undocumented site endpoints**, not an official API. Dorar is cited by other projects as carrying grades for ~220,000 narrations with grader + book.
- Design implication: **Do NOT use Dorar as a primary automated source.** Use it only as a manual human cross-check (open the Dorar page in review, record the URL), or not at all, until/unless an official API or written permission is found. Scraping its site would risk violating its terms — out of scope for Phase 2, label UNKNOWN, revisit only with explicit approval.

### 2.4 IslamWeb — no API found
- UNKNOWN: No public API for hadith (or for fatwa/Quran) was found for IslamWeb in this investigation. Treat as **not a source** for the pipeline. Manual human reference only, if at all.

### 2.5 Hadith design rules (from the above)
- Allowlist collections only: Sahih al-Bukhari, Sahih Muslim, Sunan Abi Dawud, Jami` at-Tirmidhi, Sunan an-Nasa'i, Sunan Ibn Majah, Muwatta Malik (the fawazahmed0 / sunnah.com coverage). No other collection without a new allowlist entry.
- Grade policy: publish only hadith graded **Sahih or Hasan** by a named grader (or Sahih by inclusion in Bukhari/Muslim). **Da`if / Mawdu` = never publish as authentic;** if a topic needs one, it goes to needs-review and must be labelled with its grade, never presented as authentic.
- Never issue fatwas/rulings; no legal conclusions from a hadith. Store the exact Arabic matn only as retrieved; do not paraphrase it into the voiceover as if it were the hadith wording — paraphrase must be clearly separate from the quoted text.
- A newer third-party API, sahih-al-bukhari.com/api (60 req/min, 2,000/day, Arabic text of the six books with grade+grader), was found in search results — **UNVERIFIED against official docs, do not adopt without a Phase 3 check.**

---

## 3. Economic data

### 3.1 World Bank Indicators API (RECOMMENDED primary)
- VERIFIED (official): https://datahelpdesk.worldbank.org/knowledgebase/articles/898581 (API Basic Call Structures) and https://datahelpdesk.worldbank.org/knowledgebase/articles/898599-api-indicator-queries
- VERIFIED: Base `https://api.worldbank.org/v2`, GET only, **no API key, no signup**. `format=json` required (default is XML). Data query: `/v2/country/{codes}/indicator/{indicator}?format=json`, e.g. GDP `NY.GDP.MKTP.CD`, GDP growth `NY.GDP.MKTP.KD.ZG`, population `SP.POP.TOTL`, unemployment `SL.UEM.TOTL.ZS`. Parameters: `date=YYYY` or `YYYY:YYYY`, `mrv=N` (most recent values), `per_page` (default 50, max 1000), max 60 indicators per call, max 4,000 chars URL.
- VERIFIED: Response is `[metadata, rows]`; rows carry `indicator{id,value}`, `country{id,value}`, `countryiso3code`, `date`, `value`, `unit`, `decimal`, `lastupdated`. ~29,500 indicators, ~70 sources; source 2 = World Development Indicators.
- UNKNOWN: No published rate limit was found in the official docs — treat as undocumented, cache aggressively, keep calls to a handful per video.
- Limitation (ESTIMATE): annual series, lag of months–years; **not suitable for daily market news / prices.** Use for structural figures (GDP, inflation, unemployment, population). Show the data year on screen.

### 3.2 IMF SDMX API (RECOMMENDED for WEO / forecasts)
- VERIFIED (via third-party checks dated 2026-09-14 / 2026-10-06, citing the official portal): legacy `dataservices.imf.org` is **dead (NXDOMAIN since Nov 2025)** — do not use any old IMF code/examples. Current API: `https://api.imf.org/external/sdmx/2.1` (SDMX 2.1) and SDMX 3.0 at data.imf.org, **no key, no signup** for open flows including World Economic Outlook (WEO).
- VERIFIED: WEO gives real GDP growth, inflation, current account, debt, population, with IMF staff projections ~5 years ahead; vintage dataflows freeze a publication round. Terms (IMF copyright page, eff. 2024-10-11): downloading/copying/derivative works/publication/distribution permitted **with attribution**.
- UNKNOWN: No published rate limit; treat as undocumented. SDMX keys are opaque dot-delimited dimension codes (e.g. `NPL.NGDP_RPCH.A`) — Phase 3 must build a small indicator-code map, not guess codes at runtime.
- Limitation: WEO is substantially forecast — the video must label projections as projections and give the WEO vintage date and the `LATEST_ACTUAL_ANNUAL_DATA` year.

### 3.3 FRED (Federal Reserve Bank of St. Louis) — USE WITH CAUTION / LIKELY AVOID
- VERIFIED (multiple sources, incl. FRED docs via third-party reviews dated 2026-09/10): free API key from a free FRED account, **120 requests/minute**, 800,000+ series, `https://api.stlouisfed.org/fred/`, `file_type=json` needed (default XML), key in `api_key` query param (v1).
- **VERIFIED (terms risk): FRED's Terms of Use forbid (a) storing, caching or archiving FRED content, and (b) using the API to develop or train AI / machine-learning systems (LLMs included).** Attribution notice required; some third-party series need the owner's permission beyond personal use. Source: https://fred.stlouisfed.org/legal/ via reviews at https://docs.pyeconomics.dev/en/main/autoapi/pyeconomics/data/providers/fred/index.html and https://www.anchorterminal.com/tools/fred
- Design implication: **storing a FRED value in the project's SQLite (sources table) would conflict with the no-storing clause as written.** Either (i) do not use FRED at all and use World Bank/IMF instead, or (ii) fetch live at render time, do not persist the value, and get a legal read of the terms first. Recommended: **avoid FRED in Phase 3** unless the parent explicitly accepts this risk after reading the terms.

### 3.4 Other economic sources — UNKNOWN / Phase 3
- Central banks / national statistical agencies (e.g. Central Bank of Egypt, CAPMAS, Saudi SAMA/GASTAT): no API terms were verified in this investigation. **UNKNOWN — list as Phase 3 verification items;** for daily market/news figures the pipeline needs a named, dated, reputable outlet per video, recorded in the sources table, not a generic "news" claim.
- No market-price / FX / stock-price API is recommended here (real-time prices need a licensed feed; do not present scraped prices).

---

## 4. General facts
- VERIFIED: **Wikidata** — data under **CC0 (no rights reserved)**, free public APIs (Wikibase REST, MediaWiki Action API, SPARQL at https://query.wikidata.org/sparql), no paid tier; must follow the User-Agent policy, robot policy, maxlag, and 429/Retry-After handling. Source: https://www.wikidata.org/wiki/Wikidata:Data_access and https://www.mediawiki.org/wiki/Wikimedia_APIs/Access_policy
- VERIFIED: **Wikipedia text** is CC BY-SA (attribution + share-alike) — usable for facts with attribution, but Wikipedia is a *secondary* source: for a general-facts video, require at least one reliable source and prefer the primary source Wikipedia cites. MediaWiki Action API `https://en.wikipedia.org/w/api.php` (Arabic: `https://ar.wikipedia.org/w/api.php`), REST summary endpoint; a descriptive User-Agent header is required.
- Design implication: general niche = Wikidata/Wikipedia as a *finding aid* + the cited primary source as the recorded source; flag anything unverifiable to needs-review.

---

## 5. Security / reliability design input

### 5.1 Secrets management
- VERIFIED (official GitHub Docs): GitHub Actions secrets are encrypted with Libsodium sealed boxes before reaching GitHub, stored at repository / environment / organisation level, injected only when explicitly referenced as `${{ secrets.NAME }}` in a workflow, and automatically redacted from logs (redaction is best-effort, not guaranteed for transformed values). Limits: up to 100 repository secrets, 100 environment secrets, 1,000 organisation secrets. Secrets are **not** passed to workflows triggered from forked-repo PRs (except `GITHUB_TOKEN`).
  - Sources: https://docs.github.com/en/actions/concepts/security/secrets ; https://docs.github.com/en/enterprise-server@3.12/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions ; https://docs.github.com/en/rest/authentication/keeping-your-api-credentials-secure
- VERIFIED (official guidance): "Don't push unencrypted authentication credentials like tokens or keys to any repository, even if the repository is private. Instead consider using a GitHub Actions secret" — and never hardcode credentials in code.
- Design: local dev = `.env` (git-ignored) + committed `.env.example` (names only, no values); CI = GitHub Secrets (prefer **environment secrets** for publish tokens, so a job must reference the `production` environment); pin third-party Actions to a full commit SHA; never `echo` a secret; never `set -x` in a step that touches one; rotate immediately if a secret ever appears in git history (removal alone is not enough). Enable GitHub secret scanning / push protection on the repo.

### 5.2 Telegram bot token handling
- VERIFIED (official): Telegram Bot API — https://core.telegram.org/bots/API (Bot API 10.5, Nov 2026). Two **mutually exclusive** update methods: `getUpdates` long polling, or webhook via `setWebhook`; "you will not be able to receive updates using getUpdates for as long as an outgoing webhook is set up". Updates are stored server-side **no longer than 24 hours**.
- VERIFIED: Long polling — confirm with `offset = last update_id + 1`; `timeout` up to 50s-ish long poll; `limit` 1–100. Webhook — HTTPS only, ports 443/80/88/8443, `secret_token` (1–256 chars) returned in header `X-Telegram-Bot-Api-Secret-Token` for verification; also a secret path in the URL is recommended in the Bots FAQ (https://core.telegram.org/bots/faq).
- Design: bot token = a password — GitHub Secret / `.env` only, never in code, logs, or the Telegram message itself. Approval handler must check `update.callback_query.from.id == APPROVED_TELEGRAM_USER_ID` (single allowlisted ID, from env) **before** any state change; ignore all other users silently (log only). For this project (1–5 videos/day, no persistent host guaranteed), **scheduled polling (GitHub Actions / Muse cron calling getUpdates)** is the fit — see parent Phase 2 doc; webhook needs a public HTTPS endpoint and a persistent server, which the ephemeral VM cannot provide.

### 5.3 Instagram long-lived token refresh (official Meta flow)
- VERIFIED (Meta docs via multiple 2026 guides checked against them): two login flavours — **Instagram Login** (`graph.instagram.com`) and **Facebook Login** (`graph.facebook.com`). Publishing needs a Business/Creator account and the publish permission (`instagram_business_content_publish` on Instagram Login; `instagram_content_publish` on Facebook Login) plus `instagram_business_basic`.
- VERIFIED flow (Instagram Login): authorisation code (1 hour, single use) → short-lived token (1 hour) → exchange server-side with app secret: `GET graph.instagram.com/access_token?grant_type=ig_exchange_token&client_secret=…&access_token=…` → **long-lived token, ~60 days** (`expires_in` ≈ 5,184,000 s). Refresh: `GET graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token&access_token=…` — only when the token is **at least 24 hours old and still valid**; each refresh restarts the 60 days. An expired token **cannot** be refreshed — re-login is the only fix. Read `expires_in` from every response; do not hard-code 60 days (Meta warns lifetimes may change).
- VERIFIED flow (Facebook Login / Graph API): short-lived user token (~1–2 h) → `GET graph.facebook.com/oauth/access_token?grant_type=fb_exchange_token…` → long-lived user token (~60 days) → `GET /me/accounts` → **Page access token with no expiration date** (when minted from a long-lived user token). There is **no refresh endpoint for Facebook user tokens**; the Page token is the durable credential. Page token still dies if the user changes password, loses the Page role, or removes the app. Data access separately expires 90 days after last user activity.
- Design: store the token + `expires_at` in GitHub Secrets / the secrets store (never in the repo or DB file that gets committed); a scheduled refresh job (e.g. every ~30–50 days, or when `expires_at - now < 15 days`) refreshes and **writes the new token back to the secret store** — note this write-back needs a GitHub PAT / API call with `secrets:write`, or a manual step; do not pretend the refresh is fully automatic until that write-back path is built and tested. Alert on Telegram at 15 / 7 / 2 days before expiry and on any refresh failure. The Instagram Basic Display API was shut down 4 Dec 2024 — do not use any guide/code that references it.

### 5.4 Idempotency / duplicate prevention
- VERIFIED (pattern, Stripe docs): an idempotency key is a client-generated unique key per *logical operation* (UUIDv4 recommended, ≤255 chars, no sensitive data in it), sent with the mutating request; the server stores the key + request hash + status + cached response, returns the cached response on retry, returns 409 if still in progress, and 422 if the same key arrives with a different body. Keys may be pruned after ≥24 h.
  - Source: https://docs.stripe.com/api/idempotent_requests
- Design for this factory (SQLite, no Redis): tables `idempotency_keys(key TEXT PRIMARY KEY, operation TEXT, request_hash TEXT, status TEXT /* in_progress|completed|failed */, response_json TEXT, created_at, expires_at)` and a `UNIQUE` constraint on the publish key. Publish flow: `BEGIN IMMEDIATE; INSERT … ON CONFLICT DO NOTHING` — only the winner proceeds; losers read the stored status. Approval binding: approval is valid only for the tuple `(video_id, video_sha256, script_version, caption_version)`; any change to script/caption/video after approval invalidates it (stale-approval rejection). Telegram `callback_query.id` + `update_id` are also deduplicated: record every processed `update_id` (UNIQUE) and every `callback_query.id`; a replay returns the already-recorded outcome without re-executing. Publish itself uses a deterministic key `publish:{video_id}:{video_sha256[:12]}` and checks `publish_log` for an existing `instagram_media_id` for that video before calling the API.

### 5.5 SQLite backup / recovery
- VERIFIED (official): https://www.sqlite.org/lang_vacuum.html — `VACUUM INTO 'file.db'` (SQLite 3.27+) creates a consistent, compacted snapshot of a live database without changing the original; the target must not already exist (or must be empty). The Online Backup API (Python `sqlite3.Connection.backup()`, CLI `.backup`) copies page-by-page and is safe on a live DB.
- Design: **never `cp` a live `.db` file** (WAL/`-wal`/`-shm` can make the copy inconsistent). Daily: `VACUUM INTO` to a timestamped file under `~/workspace/faceless-factory/backups/`, then `PRAGMA integrity_check` on the copy, keep 7 daily + 4 weekly copies, copy one off-machine (GitHub repo *as a release asset is not suitable* — use the same object storage as videos, or a second location; decide in Phase 3). Enable WAL mode + `PRAGMA foreign_keys=ON` + `busy_timeout`. Restore test: restore the backup into a scratch DB and run integrity check + row counts — a backup that has never been restore-tested does not count. Note: the SQLite file itself must **never be committed to git as the live store** (concurrency/corruption/secret-exposure); if a copy is committed for portability it is a *snapshot export*, not the live DB.

---

## 6. Recommended source stack (summary for Phase 2)
| Need | Primary | Fallback / cross-check | Key / cost |
|---|---|---|---|
| Quran text | Tanzil Uthmani file, local pinned copy (CC BY 3.0) | AlQuran Cloud API `quran-uthmani` (no key) | $0, no key |
| Quran cross-check | AlQuran Cloud | Quran.com v4 (legacy, no key) | $0 |
| Hadith text+grade | sunnah.com API (key, manual approval) | fawazahmed0/hadith-api (Unlicense, no key, jsDelivr) | $0, key gated |
| Hadith grade check | Dorar — manual human check only | — | UNKNOWN / no API |
| Economic (structural) | World Bank API v2 (no key) | IMF SDMX 2.1 WEO (no key) | $0 |
| Economic (daily/market) | UNKNOWN — no source verified; Phase 3 item | — | — |
| General facts | Wikidata (CC0) + Wikipedia (CC BY-SA) as finding aid | Cited primary source | $0, User-Agent required |
| Secrets | GitHub Secrets (environment-level for publish) + local `.env` git-ignored | — | $0 |
| Telegram | Bot API getUpdates polling (scheduled) | Webhook only if a persistent HTTPS host exists | $0 |
| Instagram token | Long-lived token, refresh ≥24h old / <60d; Page token (no expiry) on Facebook Login path | Re-login on expiry | $0 |

## 7. UNKNOWN items (must be resolved in Phase 3, not assumed)
1. sunnah.com API key: approval time, rate limits, grant for this use case.
2. AlQuran Cloud / World Bank / IMF / Wikidata: exact (undocumented) rate limits — design with caching + backoff, do not hard-code numbers.
3. Dorar: no official public API — manual check only.
4. IslamWeb: no API found.
5. FRED: terms conflict with storing values — avoid unless terms are re-read and the risk is explicitly accepted.
6. Daily market/news figures: no licensed, dated source verified yet.
7. Quran.com v4 longevity (transition to OAuth2 Foundation API).
8. sahih-al-bukhari.com/api: found but unverified — do not adopt without checking.
9. Instagram token write-back: how a refreshed token gets back into GitHub Secrets automatically (needs a PAT with secrets:write or a manual step).
10. Central-bank / national-statistics APIs (Egypt CAPMAS/CBE etc.): not verified.

## 8. Source list (retrieval date 2026-12-03)
- https://tanzil.net/pub/download/v1.0/ ; https://tanzil.ca/docs/Text_License
- https://legacy.alquran.cloud/api
- https://api-docs.quran.com/docs/content_apis_versioned/4.0.0/verses-by-verse-key/
- https://sunnah.com/developers ; https://github.com/sunnah-com/api/blob/b12e6360/spec.v1.yml ; https://docs.islamic.app/api-reference/hadith-hadiths
- https://github.com/fawazahmed0/hadith-api
- https://pub.dev/packages/dorar_hadith
- https://datahelpdesk.worldbank.org/knowledgebase/articles/898581 ; https://datahelpdesk.worldbank.org/knowledgebase/articles/898599-api-indicator-queries
- https://fred.stlouisfed.org/legal/ (via https://docs.pyeconomics.dev/en/main/autoapi/pyeconomics/data/providers/fred/index.html and https://www.anchorterminal.com/tools/fred)
- https://www.wikidata.org/wiki/Wikidata:Data_access ; https://www.mediawiki.org/wiki/Wikimedia_APIs/Access_policy
- https://docs.github.com/en/actions/concepts/security/secrets ; https://docs.github.com/en/rest/authentication/keeping-your-api-credentials-secure
- https://core.telegram.org/bots/API ; https://core.telegram.org/bots/faq
- https://docs.stripe.com/api/idempotent_requests
- https://www.sqlite.org/lang_vacuum.html
- Meta token flow: https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media (cited in guides), plus 2026 guides checked against Meta docs: https://www.postzen.dev/blog/how-to-get-instagram-access-token , https://postgate.studio/blog/instagram-long-lived-access-token-60-days , https://www.outstand.so/blog/facebook-instagram-long-lived-page-access-token
