# Quant research coordinator — v0.2 implementation candidate

Local CLI, not a fifth HTTP service. Implements the v0.2 job envelope and orchestration for import-fixture, refresh, register, screen, batch-screen, backtest, forward, research, inspect and resume. No computation or provider SDKs.

## Setup

Python 3.12+ in a separate environment. `pip install -e .` then `python -m coordinator --help`. Apply `migrations/001_research.sql` as the research owner; infra must grant the runtime privileges listed in the migration and SELECT on the explicitly referenced published metadata views (dataset, instrument identity, sessions, strategy versions and signal-run manifests). Set `RESEARCH_DSN` to the non-owner runtime DSN. Configure `MARKET_URL`, `SIGNAL_URL`, `BACKTEST_URL`, `EVALUATION_URL` (default localhost ports 8001–8004; provisional). No bulk views required. Root Compose/roles belong to infra. Do not run as superuser.

## Usage

From coordinator directory, after installing and starting dependencies:

```
python -m coordinator import-fixture --name golden-v1
python -m coordinator register --strategy explorer.json
python -m coordinator batch-screen --config batch.json
python -m coordinator inspect --experiment UUID_FROM_OUTPUT
python -m coordinator resume --experiment UUID_FROM_OUTPUT
python -m coordinator resume --experiment UUID_FROM_OUTPUT --retry-failed
```

The `golden-v1` import uses S1's trusted built-in `fixture` provider for `GOLD`
from 2024-07-01 through 2024-07-03. Override its configuration via
`GOLDEN_FIXTURE_CONFIG` only with the same validated provider, ticker and date
contract; arbitrary CSV cannot self-certify its action coverage. Use actual
strategy version UUIDs from registration and instrument IDs from S1 or explicit
tickers. See examples/batch.json for the shape. For a later run of an otherwise
identical config, provide a new `submission_id` UUID; identical normalized config
deduplicates to the same experiment. Use `--deadline` before the subcommand. Exit
0 success (or successful inspect), 2 invalid CLI/config, 3 failed/partial, 4
uncertain/transient. JSON stdout; safe diagnostic stderr.

Modes: `refresh` accepts nested `refresh` (S1 ingestion payload), optional expected parent. `screen` accepts a version ID, as_of, explicit universe and revision/head_at_submission. `batch-screen` accepts distinct existing version IDs (max 50); optional one refresh. `backtest` accepts one signal_run_id and ordered dates, execution, optional evaluate_backtest. `forward` accepts one signal_run_id, dates and horizons. `research` accepts strategy/strategy_version_id or signal_run_id, dates, selected packs A/B/C and as_of for A. S2 AST and S3 execution domain validation remain service-owned.

## Recovery and implementation decisions

Durable JSONB experiment snapshots and append-only transition snapshots are used instead of a normalized experiment_steps table. A session advisory lock serializes resume. Each POST envelope is persisted before sending; by-key recovery and polling reuse the same request and key. Terminal failure requires explicit --retry-failed. Batch uses the same frozen revision; a completed experiment is not recomputed. Independent branches continue after terminal failures. Uncertain transport returns resumable pending; rerun resume. Direct SQL reads restricted to metadata views. No root infrastructure or other service code modified.

## Evidence and limitations

Executed `python -m pytest -q` on Python 3.13.5: four mock-based tests pass (batch, response loss and pinned revision, failure/retry, invalid duplicate IDs). This is a partial implementation candidate, not the integrated milestone gate. Real PostgreSQL, psycopg installation, Docker, S1–S4, fixture data, permission/restore tests, benchmark and dependency resolution were unavailable. Nested payloads and remote capability compatibility need further validation; operation names use endpoint plural names pending service confirmation. Dependency pins are provisional, not a resolved lockfile. Explicit blocked descendants, full attempt timestamps, bounded manifest growth, complete typed configuration schema and all workflow acceptance cases remain unfinished. Do not deploy as production-ready. GitHub write was denied (403); no remote commit was made.
