# S1 Market Data Service — v0.3 integration candidate

Incremental changes against the accepted v0.2 integration baseline `d7dd6bf23bb2e0b52cfa786c385f683b52eb599d`. The six published v1 SQL views and migration `001_market.sql` are unchanged. See [QA_V03.md](QA_V03.md) for the actual evidence, limitations and integration gate. **Not yet accepted for real-data screening.**

## Run locally

Use a separate Python 3.12 environment and the lead's PostgreSQL 17 integrated stack. Roles and initial migration are managed by the existing root runner; runtime must use `market_runtime`, not `market_owner` or superuser. Set `MARKET_DATABASE_URL` to the runtime DSN, and `MARKET_IMPORT_ROOT` to the read-only mount. No credentials in source. Install `python -m pip install -e '.[test]'`; for explicitly approved Yahoo access use `python -m pip install -e '.[test,yahoo]'`. Start `uvicorn market_data.api:app --workers 1` (or the integrated Compose service). Offline default image needs no Yahoo package/network feed. The lead must provide a separate opt-in Yahoo image/build configuration; this service does not edit root Compose.

## API examples

All commands retain the existing envelope: `{"request_id":"11111111-1111-4111-8111-111111111111","idempotency_key":"example-1","payload":{...}}`. Use a distinct key for each new logical command; replay the same key and exact logical payload to recover the same job. Poll `GET /v1/runs/{run_id}` until terminal; only successful ingest IDs can be submitted for publication.

`POST /v1/ingestions` example payloads:

```json
{"provider":"fixture","tickers":["GOLD"],"mode":"backfill","start_date":"2024-07-01","end_date":"2024-07-03"}
```
```json
{"provider":"fixture","tickers":["GOLD"],"mode":"refresh","end_date":"2024-07-03"}
```
```json
{"provider":"yahoo","tickers":["IBM"],"mode":"repair","start_date":"2024-07-01","end_date":"2024-07-03"}
```

The Yahoo example is an unexecuted request shape, not evidence of online availability or data rights. For live refresh omit `start_date` to use earliest published coverage; unknown tickers default to three calendar years (`MARKET_BACKFILL_YEARS`, 1–30). Default end is the last completed NYSE session at admission. An explicit end later than the last completed session is rejected (including weekends/holidays after the cutoff). Repair requires explicit start/end. Refresh fetches missing expected sessions and the last ten completed sessions, coalesced into at most 252-session ranges. Yahoo also requires overlap with previously observed history and reconciles up to ten earlier known anchors; no automatic expansion outside an explicit bound. Exact logical request, resolved cutoff, planned ranges and revision parent are frozen in existing job JSON. The quality summary reports requested ranges (first 20 per symbol), actual accepted/missing counts and planning parent. Full plan stays private. The built-in GOLD fixture still contains exactly July 1–3, 2024; don't request current live coverage from it.

Publish explicitly via `POST /v1/publications`, e.g. `{"ingest_run_ids":["<ingest-run-uuid>"],"expected_parent_revision":null,"allow_partial":false}`. For a nonempty dataset use the actual pinned parent instead of null. Refresh/Yahoo plan parent must match the publication head. On stale parent submit a new attempt rather than repinning an old plan. Publication summary retains changed-bar count and adds new/corrected/unchanged counts. Identical data/metadata returns the current revision. The `refresh` capability remains false until live PostgreSQL validation passes; `refresh_preview` indicates the implemented candidate can be tested. Do not advertise it to downstream production workflows until the lead promotes the capability after verification.

CSV uses the existing relative allowlisted file reference and ticker/date/OHLCV columns (optional external_id). No verified action coverage, verified raw basis or action files accepted from ordinary CSV. `fixture` and `yahoo` are reserved provider source names for new CSV imports, preventing provenance spoofing. No paid fallback.

## Data semantics and restrictions

Yahoo candidate only accepts metadata-confirmed XNYS (vendor NYQ), USD equities, America/New_York daily bars; timestamps must be timezone-aware local midnight and map to completed sessions. `auto_adjust=False` does **not** establish raw basis. Yahoo is always `vendor_reported_unverified`, retrospective, with unknown action coverage. Adj Close is never substituted into OHLC. Provider metadata and retrieved times are retained in private ingest scopes. Stable bigint instrument ID is allocated by existing repository; the provider mapping is provisional ticker-based, not proof of issuer identity. Ambiguous/changed or missing mappings on previously published Yahoo instruments require review; no automatic ticker rename/reuse handling. Ticker reuse with identical metadata cannot be reliably identified, so no claim of point-in-time identity or survivorship-free universes.

Action-bearing histories (including splits/dividends) and changed overlapping Yahoo bar hashes are refused, including partial publications. The latter is intentionally conservative: legitimate vendor corrections also require full history review. No action storage/reconciliation workflow has been completed. Unknown action coverage remains unknown; never label a Yahoo dataset eligible for strict simulation or forward-return calculations. Only the trusted GOLD interval retains verified action-free status. Offline mock data are synthetic, not actual market data. Review Yahoo storage/usage rights before online use; an open-source wrapper is not a data licence. If Yahoo cannot be used, propose Alpaca separately with explicit entitlement/feed/basis review; no automatic fallback or subscription.

Consumer query (unchanged):

```sql
SELECT instrument_id,session_date,open,high,low,close,volume
FROM market_read.daily_ohlcv_v1
WHERE instrument_id=1 AND valid_from_rev<=1 AND (valid_to_rev IS NULL OR 1<valid_to_rev)
ORDER BY session_date;
```

## Reproduce tests

From `services/market-data` in the service environment:

```sh
python -m pip install -e '.[test]'
python -m pip check
python -m pytest -q tests/test_domain.py tests/test_refresh.py tests/test_yahoo_mock.py
python -m compileall -q src tests
```

The lead's original root runner (PowerShell) remains unchanged: `./scripts/start-local.ps1`, `./scripts/test-all.ps1 -Scope Database -InstallDependencies`, then `./scripts/test-all.ps1 -Scope All`. The original `tests/integration/test_postgres.py` is preserved. The new live refresh case expects GOLD baseline publication and uses `MARKET_TEST_DSN`, `MARKET_TEST_URL` (default `http://127.0.0.1:8001`). The extra direct repository revision/concurrency test requires its own freshly migrated disposable database with **no live worker**, provided as `MARKET_V03_DISPOSABLE_DSN` (market_runtime). In the service environment run `python -m pytest -q tests/integration/test_v03_disposable.py -ra`. Never point the disposable test at a shared/integrated or production DB. Do not run online provider smoke without explicit access/rights approval. See QA record for blocked tests, dependency record, and lead requests.
