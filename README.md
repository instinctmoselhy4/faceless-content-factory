# Faceless Content Factory — Foundation (Phase 3, narrow scope)

Foundation layer only: config system, SQLite database + Repository,
interfaces + deterministic mocks, job state machine, pure approval logic,
and a mock dry run. No network, no accounts, no credentials, no real
rendering, no Telegram/Instagram code, no GitHub Actions.

## Run the dry run (mock, offline)

```bash
python3 -m factory dry-run --niche general
```

State lives in `data/factory.db` (git-ignored). Run it again after killing
it mid-run: it resumes from the last checkpoint with no duplicates.

## Tests

```bash
python3 -m pytest tests/ -v
```

## Layout

- `config/niches/` — one YAML file per niche (add a niche = add one file)
- `config/accounts/` — placeholder accounts only
- `config/schema/` — human-readable schema notes
- `src/factory/` — core, interfaces, mocks, db, jobs, cli
- `migrations/` — versioned plain-SQL migrations
- `tests/` — pytest, no skipped tests
- `docs/` — Phase 1/2 reports (kept, untouched)
