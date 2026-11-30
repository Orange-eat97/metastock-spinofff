# S1 Market Data Service — partial implementation

This package is a local work-in-progress for the v0.2 shared and S1 contracts. It is not a completed milestone or production-ready service. No other services or root infrastructure are modified.

## Run locally

Requires Python 3.12 and PostgreSQL 17. The infra agent must provision `market_owner`, `market_runtime`, `signal_runtime`, `backtest_runtime`, `evaluation_runtime`, `research_runtime` and grant owner database CREATE. Apply `migrations/001_market.sql` once as `market_owner`. Set `MARKET_DATABASE_URL` to a non-owner runtime connection URL; set `MARKET_IMPORT_ROOT` to a read-only directory. `pip install -e '.[test]'`; `uvicorn market_data.api:app --workers 1`. Optional `pip install -e '.[yahoo]'` (not verified). Never use owner credentials in runtime.

POST `/v1/ingestions` with `{"request_id":"11111111-1111-4111-8111-111111111111","idempotency_key":"fixture-1","payload":{"provider":"fixture","tickers":["GOLD"],"start_date":"2024-07-01","end_date":"2024-07-03"}}`. Poll `/v1/runs/{run_id}`; then POST `/v1/publications` with the same envelope structure, a new key and payload `{"ingest_run_ids":["<run_id>"],"expected_parent_revision":null,"allow_partial":false}`. Poll again and query published views at returned revision. CSV columns ticker,date,open,high,low,close,volume (optional external_id). CSV uses unverified basis and unknown action coverage only. Fixture is synthetic, verified action-free only within its actual three sessions. The published view types are declared in the migration. Consumer query:

```sql
SELECT instrument_id,session_date,open,high,low,close,volume
FROM market_read.daily_ohlcv_v1
WHERE instrument_id=1 AND valid_from_rev<=1 AND (valid_to_rev IS NULL OR 1<valid_to_rev)
ORDER BY session_date;
```

## Tests and blockers

`PYTHONPATH=src pytest -q` passed seven pure tests in Python 3.13.5 (calendar, duplicate, invalid bar, missing sessions, path confinement). PostgreSQL, psycopg and Docker unavailable here; DB migration, API, concurrency, security and worker not executed. GitHub API rejects writes (403). No online provider smoke. The migration and repository are unverified and need integration review. No tested transitive lockfile or image digest. Remaining: actions ingestion/revisions, instrument-ID requests, full provider identity/lifecycle mapping, incremental missing/reconciliation fetch, retries and vendor rights checks, split reconciliation, explicit deletion, heartbeat/fencing, strict request cap and API validation envelope, bounded batched staging/reads, integration/permission/rollback/benchmark tests and canonical lead fixture. Current per-row SQL is not suitable for scale. Default range/idempotency across dates needs review. XNYS calendar used as proxy for the supported US exchanges; verify exchange-specific exceptions. Yahoo bars always unverified; action-bearing Yahoo responses rejected, not treated as clean. No paid vendor, no automatic fallback, no rights or performance claim.
