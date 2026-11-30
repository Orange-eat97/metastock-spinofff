# S3 Backtesting Service (v0.2 candidate)

Independent per-equity hypothetical simulation. Uses published market_read and signal_read views, and writes only backtest_private. No upstream HTTP or source imports. Shared contract v0.2, execution semantics hypothetical-1.

## Verification gate

This is an **unverified implementation candidate**, not milestone M4 acceptance. The coding environment did not have backtesting.py, psycopg, PostgreSQL, Docker or Python 3.12; network dependency installation was unavailable. No backend or database acceptance tests were run. Worker startup runs a compatibility spike and refuses to claim jobs if it fails. If the pinned library cannot reproduce the contract, stop and review the adapter/ADR; do not substitute a native simulator.

## Run locally

From services/backtest, use Python 3.12 and a fresh venv:
```sh
python -m pip install -r requirements.lock
python -m pip install --no-deps -e .
python -m backtest.compatibility
python -m pytest
# Infra creates backtest_owner (schema owner), backtest_runtime, evaluation_runtime,
# coordinator_runtime and upstream schemas/grants first.
psql "$BACKTEST_OWNER_DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/001_initial.sql
# Set BACKTEST_DATABASE_URL to non-owner runtime DSN.
uvicorn backtest.api.routes:app --host 127.0.0.1 --port 8000
# Separate process, same environment:
python -m backtest.application.worker
```
Use two containers with the same image if running Docker; override worker command. Root Compose/role bootstrap belongs to infra, not this branch. Set BACKTEST_BUILD to the Git SHA. Runtime role requires explicit SELECT grants on upstream published views and USAGE on those read schemas, granted by their owners. Migration uses owner-rights views.

## API

POST /v1/backtests returns 202 or an existing terminal result (200). GET /v1/runs/{run_id}, GET /v1/runs/by-key?operation=backtests&idempotency_key=... recover submissions. POST requires request_id UUID, idempotency_key, payload with signal_run_id, market_revision, start_date, end_date and optional execution. See examples/request.json and FastAPI /openapi.json. No bulk numerical results over HTTP. Read data via versioned SQL views. Jobs stored before worker claims; one session advisory lock; recovery marks orphaned running jobs failed; stage rows hidden until publication. Failed rows retained privately.

## Policy

Fixed shares, independent capital, next-open market fills, 20% close-based target, optional signal exit and holding limit; mark-to-market at end. Sentinel bar uses first open only. No fees/slippage, zero-volume symbols excluded, action-free intervals only, verified raw or split-adjusted (fictitious units warning). No unsupported option silently substituted. Missing data excludes instrument; all unavailable fails job. Partial runs have explicit counts and reason codes. Cash/equity reconciled using Decimal (absolute 1e-6 USD or relative 1e-9); numeric(38,12) half-even at storage. Library float reconciliation failure fails run. Exchange/calendar status allowlists are provisional until S1 vocabulary is agreed. No batch, live trading, actual portfolio, corporate-action adjustments or performance claims.

## Dependency and licence notes

backtesting.py 0.6.5 (AGPL-3.0, review before distribution/commercial use), pandas 2.2.3 (BSD-3-Clause), FastAPI 0.115.12 (MIT), Pydantic 2.11.3 (MIT), psycopg 3.2.6 (LGPL-3.0), Uvicorn 0.34.2 (BSD-3-Clause), pytest 8.3.5 (MIT). Verify actual installed metadata and transitive licences. No package code vendored. Candidate direct pins are not a resolved transitive lock; build and lock verification outstanding. Replace backend via SimulatorPort only after parity and licence ADR.

## Outstanding integration evidence

Run compatibility spike and pytest in actual Python 3.12 environment; resolve full lock, exercise SQL contract against real S1/S2 views, run role/atomic/replay/crash tests, offline end-to-end pipeline, measure 100/500 symbols × 1/3 years. Review and coordinate exact S1 status/venue vocabulary. Review storage precision edge cases and backend stats extraction; no production readiness asserted.
