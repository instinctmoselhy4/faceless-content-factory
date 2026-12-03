# Phase 1 — Environment Report
Date: 2026-12-03 (checked 17:50 EET, Africa/Cairo)
Project: Faceless Content Factory — 1 video/day to start, 9:16, 1080x1920, Arabic
Status: TESTED — awaiting approval of hosting choice before Phase 2

## 1. Machine (this VM)
- OS: Ubuntu 24.04.5 LTS, kernel Linux 7.0.0-44-generic, x86_64
- CPU: 4 vCPU — AMD EPYC 9D25, AVX2 / AVX512 available
- RAM: 7.7 GiB total, 1.9 GiB available at test time (5.9 GiB used by system)
- Disk: /home/hatch = 150 GB (149 GB free) — USE THIS for all video/media. Root `/` overlay = 7.5 GB only, do not store videos there. /tmp = 512 MB.
- GPU: NONE. No NVIDIA, no /dev/dri. All rendering is CPU-only (libx264). This is fine for 1–5 short videos/day, not for heavy effects.
- Uptime at check: ~2 minutes (fresh boot). This VM is ephemeral: deployments can replace it and stop processes. Home directory (`/home/hatch`) persists; running processes do not. It CANNOT be relied on for 24/7 continuous operation.
- Network: Internet works via proxy (curl to google.com = 200/301). Raw ping is blocked (`Operation not permitted`) — use curl, not ping, for health checks.
- Scheduler on this VM: `systemctl` / systemd 255 present, but `cron` / `crontab` binary NOT found. Muse runtime cron (managed outside the VM) is the reliable scheduler here.

## 2. Tools — what is installed
| Tool | Version | Status |
|---|---|---|
| Python | 3.12.3 | OK. numpy 1.26.4, Pillow 10.2.0, requests 2.31.0 already present |
| FFmpeg / ffprobe | 8.1.2 | OK — built with libass, libfreetype, libfontconfig, libfribidi, libharfbuzz, libx264, aac |
| Node / npm | v24.22.1 / 10.9.4 | OK |
| Git | 2.43.0 | OK |
| Docker | — | NOT installed |
| n8n | — | NOT installed (npm registry shows n8n 2.50.6 available, but not installed yet — decision deferred to Phase 2) |
| sudo | passwordless (`sudo -n true` = 0) | OK — installs are possible |
| Arabic libs (pip) | arabic-reshaper, python-bidi, edge-tts | NOT installed yet — installable via pip in Phase 3; not needed because libass handles shaping (see test) |

## 3. FFmpeg + Arabic test — PASSED (verified by running it)
Test files: `~/workspace/faceless-factory/phase1-test/`
- Command: 1080x1920 color background + sine audio, burned Arabic ASS subtitles via `ass` filter, `libx264 veryfast crf 23`, `aac 128k`, 30 fps, 5 s.
- Result: `test_1080x1920.mp4` — 106 KB, 5.000 s.
- Video: h264, 1080x1920, 30/1 fps, yuv420p — CONFIRMED by ffprobe.
- Audio: aac LC, 44100 Hz, mono — CONFIRMED.
- Render time: 1.81 s for 5 s video (~2.9x realtime on a plain background; real stock-footage renders will be slower — measure in Phase 4).
- Arabic shaping: VISUALLY CHECKED from extracted frames.
- `frame_1.5s.png`: «بسم الله الرحمن الرحيم» — ligatures connected, RTL correct.
- `frame_3.5s.png`: «هذا اختبار للكتابة العربية من اليمين لليسار» — correct.
- Font resolved by libass: Noto Sans Arabic Bold (`/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf`).
- Available Arabic fonts: Noto Sans Arabic (many weights), Noto Naskh Arabic, Noto Kufi Arabic — all present via fontconfig. `fc-list:lang=ar` returns them.
- FFmpeg `ass` filter: complex shaping = auto (HarfBuzz). `subtitles` filter also present. `loudnorm` (EBU R128), `scale`, `fps`, `overlay`, `fade` filters all present.
- Note: subtitles in the test sit low (MarginV 180). Safe-zone margins for Reels UI (caption bar / buttons) will be set in Phase 4 templates — shaping itself is not the problem.

## 4. Hosting comparison (verified 2026-12-03 — do not rely on memory)
Sources checked today via search; re-verify at build time before creating accounts.

### A. This machine (Muse VM) — $0
- Pros: $0, already has FFmpeg/Python, 150 GB home, fast to test on.
- Cons: NOT 24/7. VM can be replaced, processes stop, uptime was ~2 min. No cron binary. Only suitable for dev/test + Muse-managed scheduled runs, not as a standalone always-on server.

### B. GitHub Actions (Free plan) — $0 within allowance
- Source: GitHub billing docs via search 2026-12-03: Free plan = $12 included compute/month = 2,000 standard Linux 2-core minutes, 500 MB artifact storage, 10 GB cache per repo. Public repos: standard runners free. Private repos use the allowance.
- Math for us: 1 video/day, ~5–10 min render+processing per video = ~150–300 min/month — well inside 2,000. Even 5/day (~750–1,500 min/month) fits, before API time.
- Cons: 500 MB artifact limit — videos must NOT be stored as artifacts long-term; upload to external storage or publish directly and delete. Job max runtime 6 h per job (GitHub limit — verify in Phase 2). No persistent disk between runs — state must live in the repo / SQLite committed carefully / external storage. Secrets via GitHub Secrets.
- Pros: No new account/card needed if a GitHub account exists, scheduled cron built in, reliable.

### C. Oracle Cloud Always Free (Ampere A1) — $0, if capacity allows
- CORRECTION 2026-12-03 (re-checked): Oracle cut the Always Free Ampere allocation in June 2026 from 4 OCPU / 24 GB to **2 OCPUs and 12 GB RAM total** (1,500 OCPU-hours + 9,000 GB-hours/month), plus 2× AMD Micro (1/8 OCPU, 1 GB each), 200 GB block storage, 10 TB outbound/month. Older guides still quote 4/24 — do not rely on them. Sources: Oracle Always Free docs via search 2026-12-03; https://terminalbytes.com/oracle-cloud-free-tier-changes-2026/ ; https://www.computerandmobile.com/oracle-cloud-free-tier-vps/
- Cons: Requires Oracle account + credit-card verification (identity check), capacity errors are common («out of host capacity»), ARM only (x86 images/containers will not run — need arm64 builds), idle instances can be reclaimed after 7 days under 20% CPU/network/memory. Needs manual setup + maintenance. NOT created yet — needs your explicit approval (Rule 4).
- Pros: True 24/7 VM, strongest free specs, good for Phase 8 scaling to 5/day with n8n/Docker if wanted.

### D. Other free tiers (not recommended as primary)
- AWS/GCP free tiers are 12-month trials or $300/90-day credits, not Always Free at this scale — worse than Oracle/GitHub for this project. Not pursued.

### Gemini API free tier — flagged risk (relevant to hosting + cost)
- Free tier exists, but limits changed through 2026 and vary by model/project. Google no longer publishes one fixed per-model RPM/RPD table — exact limits are shown per project in AI Studio. Third-party reports (Oct–Nov 2026) still cite Flash models in the 5–15 RPM / 20–500 RPD range, so treat any single number as dated.
- Impact: 1 video needs ~3–5 LLM calls (idea + script + fact-check + caption). At a tight daily cap, 5 videos/day could hit the Flash daily cap. Phase 2 must design for this: use Flash-Lite where possible, cache, batch, and keep a fallback (local / second model). Re-check the exact limits in AI Studio at build time — do not hard-code the numbers above.

## 5. Recommendation
**Hybrid — start here, no new paid account, no new server:**
1. Dev + test on this machine (this VM) — already done for Phase 1.
2. Scheduled production (1/day) on **GitHub Actions** — free, reliable scheduler, fits the minute budget, secrets in GitHub Secrets, state in repo/SQLite + external storage for videos.
3. **Oracle Always Free VM only later**, if/when you want 24/7 + n8n/Docker or 5/day proves too heavy for Actions. Do not create it now.

This keeps cost at $0, avoids a credit-card signup today, and leaves the Oracle path open without locking us in.

## 6. Constraints & risks for Phase 2
- No GPU — keep templates CPU-friendly (no heavy blur/3D per frame at 1080x1920).
- RAM 7.7 GB — render one video at a time; do not parallel-render 5 videos.
- VM ephemeral — every run must be idempotent + resumable from SQLite state; never assume a process survives.
- GitHub 500 MB artifacts — do not keep videos as artifacts; publish or move to Drive/object storage, then clean up.
- Gemini free-tier RPD is tight — design LLM usage sparingly (see §4).
- Instagram publishing needs Business/Creator + linked Facebook Page + Meta app review — your input will be needed in Phase 7 (exact list comes then).

## 7. What was NOT done (per checkpoints)
- No Docker / n8n installed yet — deferred to Phase 2 decision (Python + scheduler is the current lean candidate).
- No accounts created, no paid services enabled, no keys stored.
- No Phase 2 architecture, no code beyond the Phase 1 test files.

## Checkpoint — waiting for you
Approve the hosting choice before Phase 2 starts:
- Option 1 (recommended): Hybrid — this VM for dev + GitHub Actions for daily runs.
- Option 2: GitHub Actions only.
- Option 3: Oracle Always Free VM as the main host (needs your card verification + your approval to create the account).
