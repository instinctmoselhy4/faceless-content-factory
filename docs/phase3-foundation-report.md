# Phase 3 — Foundation Report (narrow scope)
**Date:** 2026-12-03 · **Status:** APPROVED by the user on 2026-12-03 · **Scope:** foundation only — no Phase 3.5 or later work started.

## 1. Summary
- Built the project scaffold under `~/workspace/faceless-factory/` with a local-only git repo (6 commits, no remote).
- Config system: YAML niches/accounts validated in plain Python; `general` enabled, `religious`/`economic` disabled stubs; `approval_required: false` is rejected. A new niche loads from one YAML file with zero code changes (proven).
- SQLite foundation: versioned migration `001_init.sql` (16 tables + `schema_migrations`), all UNIQUE constraints from the Phase 2 design, foreign keys enforced, all access through a Repository layer.
- Interfaces (LLM/TTS/Stock/Music/Storage/Publisher/ApprovalChannel) + deterministic mocks only — no network, no third-party SDKs.
- Job state machine (pending/running/succeeded/failed/needs_review/manual_action_required/cancelled), idempotent `job_key`, exponential backoff, crash resume from DB checkpoints.
- Pure approval logic (no messaging): binding to (video_id, sha256, script_version, caption_version), stale-approval invalidation, replay-safe decisions, allowlisted reviewer only.
- Mock dry run (`python -m factory dry-run --niche general`) runs the full pipeline offline and resumes after a real SIGKILL with no duplicates.
- 42 pytest tests, 42 passed, 0 failed, 0 skipped.

## 2. File tree and git log
```
.
|-- README.md
|-- config
|   |-- accounts/general_instagram.yaml
|   |-- niches/economic.yaml  (disabled stub)
|   |-- niches/general.yaml   (enabled)
|   |-- niches/religious.yaml (disabled stub)
|   `-- schema/README.md
|-- docs/  (Phase 1/2 reports, kept)
|-- migrations/001_init.sql
|-- phase1-test/  (kept)   phase2-scratch/  (kept, git-ignored)
|-- src/factory/: __init__.py __main__.py approval.py backup.py cli.py
|                 config.py db.py dry_run.py interfaces.py jobs.py mocks.py
`-- tests/: conftest.py test_approval.py test_backup.py test_config.py
            test_db.py test_dry_run.py test_jobs.py test_no_network.py
```
Git log (local only, no remote):
```
dc7cb4a Track config module (missed in earlier commit) plus existing Phase 1/2 docs and Phase 1 test artefacts
5e4db8d Tests: config, DB constraints, jobs, approval, dry-run crash, backup, no-network (42 tests)
c5318dd Mock dry-run CLI with crash-resume (deterministic run id, idempotent stages)
1a3f8b9 Interfaces + deterministic mocks, job state machine, pure approval logic
73c357e DB foundation: versioned migration 001, Repository layer, VACUUM INTO backup/restore
27e53c6 Scaffold: gitignore, env example, config system (general enabled, religious/economic disabled stubs)
```
`git ls-files | grep -E '\.env$|\.db$|\.sqlite'` → no matches (`no .env / .db tracked`). `git remote -v` → empty. `git status` → clean.

## 3. Evidence per acceptance criterion
### 1. Tree + git log; no .env / *.db tracked
Shown in §2 above (real output). `git ls-files` lists 37 files; none is `.env` or `*.db`. `.env.example` contains empty placeholder values only.

### 2. Config: valid loads; invalid fails clearly; new niche by one YAML file
Valid load (pytest `test_valid_general_niche_loads` passed). Invalid config:
```
$ PYTHONPATH=src python3 -c "from factory.config import load_all_niches; load_all_niches('/tmp/ev-config/niches')"
factory.config.ConfigError: /tmp/ev-config/niches/bad.yaml: 'approval_required' must be true — publishing without human approval is not allowed
```
New niche (one file, no code change — `space.yaml` derived from `general.yaml` by changing slug/name only):
```
$ git status --short
?? config/niches/space.yaml
$ PYTHONPATH=src python3 -c "from factory.config import load_all_niches; ..."
loaded niches: ['economic', 'general', 'religious', 'space']
space: enabled = True | approval_required = True
```
(The temporary `space.yaml` was removed after the proof; the repo is back to its clean state. The same proof is a permanent pytest test: `test_new_niche_by_yaml_only`.)

### 3. Migrations apply cleanly; each UNIQUE constraint proven by a failing duplicate insert
```
$ PYTHONPATH=src python3 -m pytest tests/test_db.py::test_migrations_apply_on_empty_db -v
PASSED (applied == [1]; all 16 tables + schema_migrations present; re-apply is a no-op)
```
Duplicate-insert evidence (seeded once, then duplicated):
```
topics_used.topic_hash   -> IntegrityError: UNIQUE constraint failed: topics_used.topic_hash
approvals.decision_id    -> IntegrityError: UNIQUE constraint failed: approvals.decision_id
approvals.callback_nonce -> IntegrityError: UNIQUE constraint failed: approvals.callback_nonce
publish_log.decision_id  -> IntegrityError: UNIQUE constraint failed: publish_log.decision_id
jobs.job_key             -> IntegrityError: UNIQUE constraint failed: jobs.job_key
```
(Each constraint is also a permanent pytest test in `tests/test_db.py`.)

### 4. Same job twice → no duplicate rows
```
before rerun: jobs 9 videos 1
$ PYTHONPATH=src python3 -m factory dry-run --niche general --db data/factory.db
run dryrun-general-001 ready for review
after rerun:  jobs 9 videos 1 ideas 1 assets 3
```
Row counts identical before/after the second run.

### 5. Dry run completes end to end; per-stage job states from the DB
```
$ PYTHONPATH=src python3 -m factory dry-run --niche general --db data/factory.db
dryrun-general-001:fact-check: succeeded
dryrun-general-001:idea: succeeded
dryrun-general-001:qc: succeeded
dryrun-general-001:ready-for-review: succeeded
dryrun-general-001:render: succeeded
dryrun-general-001:research: succeeded
dryrun-general-001:script: succeeded
dryrun-general-001:stock: succeeded
dryrun-general-001:voice: succeeded
run dryrun-general-001 ready for review
video sha256: 4a49a09da8733f0ab4b025cf0394e3fb70fdc92f3d95cfbf4d4cec4fb49b77d1
```
DB check: `videos: 1, ideas: 1, scripts: 1, captions: 1, assets: 3`, video status `ready-for-review`, all 9 jobs `succeeded`, attempts 0.

### 6. Crash test: kill mid-run, rerun, resume with no duplicates
Real SIGKILL while the run was mid-flight (slow mode, 0.5 s/stage):
```
jobs before kill: [('idea', 'succeeded'), ('research', 'running')]
killed, returncode: -9
jobs after kill:  [('idea', 'succeeded'), ('research', 'running')]
videos after kill: 0
--- rerun ---
run dryrun-general-001 ready for review
jobs after resume: [('fact-check', 'succeeded'), ('idea', 'succeeded'), ('qc', 'succeeded'),
  ('ready-for-review', 'succeeded'), ('render', 'succeeded'), ('research', 'succeeded'),
  ('script', 'succeeded'), ('stock', 'succeeded'), ('voice', 'succeeded')]
videos: 1 total jobs: 9
CRASH TEST PASSED
```
The stale `running` research job was re-claimed and completed; no duplicates. (The same scenario is a permanent pytest test using a real `kill`, plus a deterministic `FACTORY_CRASH_AFTER=script` variant.)

### 7. Approval logic tests pass
`tests/test_approval.py`: 11 tests, all passed — valid approval, hash/script/caption change each invalidates, silence is never approval, rejected is not valid, duplicate replay creates no second row, a second different decision is rejected, duplicate create is replay-safe, unauthorized reviewer rejected, unknown decision_id rejected.

### 8. Full pytest run
```
$ PYTHONPATH=src python3 -m pytest tests/
============================== 42 passed in 2.56s ==============================
```
42 passed, 0 failed, 0 skipped, 0 xfail. (Full per-test list was captured in the run: approval 11, backup 3, config 7, db 10, dry-run 5, jobs 4, no-network 2.)

### 9. Proof of no network
(a) Dry run inside a network namespace with no interfaces:
```
$ unshare -n env PYTHONPATH=src python3 -m factory dry-run --niche general --db data/nonnet.db
run dryrun-general-001 ready for review
video sha256: 4a49a09da8733f0ab4b025cf0394e3fb70fdc92f3d95cfbf4d4cec4fb49b77d1
exit: 0
$ unshare -n python3 -c "import socket; socket.create_connection(('8.8.8.8', 53), timeout=3)"
OSError: [Errno 101] Network is unreachable
```
(b) Pytest `test_dry_run_with_sockets_blocked` monkeypatches `socket.socket`/`create_connection` to raise and the dry run still completes. (c) `test_mocks_use_no_network_modules` asserts the mocks' source references no socket/requests/urllib/http.client.

### 10. Secrets scan
```
$ git grep -n -i -E 'api[_-]?key\s*=\s*["'"'"'][^"'"'"' ]{8,}|password\s*=\s*["'"'"'][^"'"'"' ]+|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16}' -- .
NO REAL SECRET PATTERNS FOUND
$ git grep -n -i -E 'api_key|password' -- .env.example src/ tests/
.env.example:4:GEMINI_API_KEY=
.env.example:8:PIXABAY_API_KEY=
```
Only empty placeholder names in `.env.example`; no values anywhere.

### 11. Backup/restore: snapshot, integrity_check, restore, job resumes
```
$ PYTHONPATH=src python3 -m factory backup --db data/factory.db --to data/snap.db
ok
snapshot integrity_check: ok
snapshot jobs: 9
$ PYTHONPATH=src python3 -m factory restore --from data/snap.db --to data/restored.db
ok
restored integrity_check: ok
restored jobs: 9 videos: 1
$ PYTHONPATH=src python3 -m factory dry-run --niche general --db data/restored.db
run dryrun-general-001 ready for review
```
Restore refuses to overwrite an existing target without an explicit flag (pytest `test_restore_refuses_existing_target`).

## 4. TESTED / NOT TESTED / ASSUMED
**TESTED:** config validation (valid/invalid/new-niche); migrations on an empty DB; all five UNIQUE constraints (duplicate insert fails); FK enforcement; job idempotency, illegal transitions, backoff counters, stale-running resume; approval binding/invalidation/replay/authorization; dry run end-to-end + rerun + real SIGKILL resume + env crash-after; backup (VACUUM INTO) + integrity_check + restore + resume from restored DB; no-network dry run (namespace + socket-blocked + source check); secrets scan.
**NOT TESTED (out of scope for this phase):** real FFmpeg rendering; real TTS/LLM/stock calls; Telegram/Instagram/storage/GitHub Actions; Turso/Neon portability of the SQL (portable SQL was used, but not executed against Turso/Neon); performance at 5 videos/day; Arabic rendering (Phase 3.5).
**ASSUMED:** the deterministic mock topic (`general-mock-topic-001`) is acceptable as the dry-run fixture; the runtime DB default location `data/factory.db` (git-ignored) is acceptable; `videos_per_day: 0` for disabled stubs is acceptable.

## 5. Deviations from this prompt
- **None in scope.** Two small additions, both conservative: (a) a default runtime DB path `data/factory.db` (git-ignored via `*.db`) so the CLI works with no arguments; (b) `tests/__init__.py` (empty, for test-package imports). One implementation note: `fail_job()` writes the `failed` state directly through `Repository.update_job()` rather than the guarded `transition()` helper, because failure is always legal from `running` and must also record attempts/backoff atomically; all other transitions go through the guard.
- One correction made during the work: `src/factory/config.py` was missed in the third commit and was caught by `git status` before delivery; it is now tracked (commit `dc7cb4a`). No code was changed by that fix.

## 6. Dependencies installed (exact versions)
- PyYAML 6.0.1 — already present, not installed by me.
- pytest 9.2.0 — installed via `pip3 install --break-system-packages pytest` (pulled iniconfig 2.3.1, pluggy 1.7.0, pygments 2.21.0). This was the only installation; it contacted PyPI only, no service account or credential was involved.
- Everything else is Python 3.12.3 standard library.

## 7. Questions and ambiguities
1. The prompt says the dry run must support "kill the process mid-run" — implemented with a deterministic run id and per-stage jobs; a `--slow` flag (0.5 s/stage) exists only to make the kill window observable in tests. Is that flag acceptable to keep?
   **Resolved 2026-12-03: user approved keeping `--slow`.**
2. `topics_used` is keyed by topic hash with an optional `video_id`; on resume the video id is back-filled. Is that the intended semantic, or should a topic be marked used only when its video exists?
   **Resolved 2026-12-03: user deferred to the assistant — keep current behavior (mark at idea stage, back-fill video_id on resume). A topic is burned if its video fails, which is the safer side against duplicates.**
3. The `research` stage currently records a mock source with `video_id NULL` (the video is created in the `script` stage). Should sources instead be attached to the video after it exists, or is a NULL video_id acceptable for the foundation?
   **Resolved 2026-12-03: user agreed — sources are now attached after the video exists. Changed in `src/factory/dry_run.py`: the research stage only does the mock lookup; the source row is inserted in the script stage with the video_id. Verified: 42 tests pass, dry run shows 0 NULL sources.**
4. Should the `data/` runtime directory be committed as an empty placeholder (e.g. with `.gitkeep`), or stay fully git-ignored as now?
   **Resolved 2026-12-03: user approved keeping `data/` fully git-ignored as now.**

## 8. Risks or issues discovered
- **Evidence-script path bug (mine, fixed, no code impact):** my first crash-evidence script lived in `data/`, so its DB path resolved to `data/data/crash3.db` and the poll loop saw an empty DB. The fix was to run the evidence from the project root. The production code was never at fault; the pytest crash test (real kill) passed throughout.
- **Stale `running` jobs are only detectable as stale by the next run** — there is no heartbeat/timestamp check in this phase; a job left `running` is re-claimed on the next run of the same `job_key`. A future phase may want a stale-after timeout.
- **SQLite `VACUUM INTO` requires the target file not to exist** — the backup function removes a previous snapshot at the same path first; that is documented in `backup.py`.
- **No concurrency control beyond SQLite itself** — two processes running the same dry run concurrently could interleave; the UNIQUE constraints prevent duplicate rows, but the design assumes one runner at a time (enforced later by the orchestrator's concurrency group).

## 9. Confirmation checklist
- [x] No accounts created.
- [x] No API keys, tokens, or credentials created, requested, or stored. `.env.example` has empty placeholder values only.
- [x] No network calls to any external service by the code, dry run, or tests (proven in §3.9; the only network use in the whole phase was the `pip install pytest` from PyPI, as the prompt's dependency rule anticipates).
- [x] No GitHub remote created, nothing pushed. Local git only.
- [x] No production rendering, Telegram/Instagram/storage code, or GitHub Actions workflows.
- [x] No third-party service SDK imported. Dependencies: stdlib + PyYAML + pytest only.
- [x] All project files under `~/workspace/faceless-factory/`; `docs/` and `phase2-scratch/` untouched (only read). Evidence DBs under `data/` were removed after the runs; `git status` is clean.
- [x] Nothing out of scope: no Phase 3.5 or later work started.
- [x] Every claim above is backed by real output shown in §3. No skipped, xfail, or disabled tests.
