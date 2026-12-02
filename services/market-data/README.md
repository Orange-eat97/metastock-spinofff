# S1 Market Data Service — v0.3 integration candidate

v0.4 incremental candidate against `193b70fa27276ae2d0b72c2a9883bdf13021bb79`. The six published v1 SQL views, existing revision system and migration `001_market.sql` are unchanged. See [QA_V04.md](QA_V04.md) for this candidate’s actual evidence and limitations; [QA_V03.md](QA_V03.md) remains the historical development record. **v0.4 database and provider acceptance remain pending.**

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

Publish explicitly via `POST /v1/publications`, e.g. `{"ingest_run_ids":["<ingest-run-uuid>"],"expected_parent_revision":null,"allow_partial":false}`. For a nonempty dataset use the actual pinned parent instead of null. Refresh/Yahoo plan parent must match the publication head. On stale parent submit a new attempt rather than repinning an old plan. Publication summary retains changed-bar count and adds new/corrected/unchanged counts. Identical data/metadata returns the current revision. The accepted v0.3 refresh capability (`refresh=true`, `refresh_preview=false`) is preserved. The v0.4 action-policy and Nasdaq extensions require their own acceptance gate.

CSV uses the existing relative allowlisted file reference and ticker/date/OHLCV columns (optional external_id). No verified action coverage, verified raw basis or action files accepted from ordinary CSV. `fixture` and `yahoo` are reserved provider source names for new CSV imports, preventing provenance spoofing. No paid fallback.

## Data semantics and restrictions

Yahoo accepts metadata-confirmed XNYS (NYQ) or XNAS (NMS/NGM/NCM), USD equities, America/New_York daily bars; timestamps must be timezone-aware local midnight and map to completed sessions. `auto_adjust=False` does **not** establish raw basis. Yahoo is always `vendor_reported_unverified`, retrospective, with unknown action coverage. Adj Close is never substituted into OHLC. Provider metadata and retrieved times are retained in private ingest scopes. Stable bigint instrument ID is allocated by existing repository; the provider mapping is provisional ticker-based, not proof of issuer identity. Ambiguous/changed or missing mappings on previously published Yahoo instruments require review; no automatic ticker rename/reuse handling. Ticker reuse with identical metadata cannot be reliably identified, so no claim of point-in-time identity or survivorship-free universes.

### Yahoo action policy (v0.4)

The optional `action_policy` field is valid in the Yahoo ingestion payload. Omission or explicit `refuse` uses strict legacy behavior and canonicalizes to the same logical hash; `allow_reported` is Yahoo-only, participates in the logical hash, and is frozen in the private plan. CSV and fixtures retain their existing behavior. Example opt-in payload (use only in an approved environment):

```json
{"provider":"yahoo","tickers":["CVNA","AAPL"],"mode":"refresh","start_date":"2025-09-22","end_date":"2026-11-30","action_policy":"allow_reported"}
```

| Yahoo metadata / input | Result |
|---|---|
| NYQ, USD, EQUITY, America/New_York | XNYS |
| NMS / NGM / NCM, USD, EQUITY, America/New_York | XNAS |
| Anything else, identity drift, ambiguous mapping | Refuse |
| Finite nonnegative dividends/splits, all zero | Strict and opt-in accept otherwise valid bars |
| Positive dividend or split (reported new/old ratio) | Strict refuses; opt-in accepts otherwise valid bars and reports diagnostics |
| Negative, nonfinite, missing required action fields, unsupported nonzero capital gains or unknown columns | Refuse in both modes |
| Missing sessions, invalid OHLCV, unsupported timestamps | Refuse in both modes; no partial Yahoo publication |
| Changed overlapping Yahoo bar hash | Refuse in both modes; no automatic reconciliation or repin |

The Yahoo provider still uses `auto_adjust=False`, `actions=True`, `back_adjust=False`, `repair=False`, `prepost=False`. No OHLCV adjustment, cash accounting, action row fabrication or change in price basis. Coverage remains `unknown`, basis remains `vendor_reported_unverified`. Bounded private quality metadata records up to 20 observed events globally, counts by symbol and type, reported values/dates and truncation. These are observations, not a complete action ledger. Published coverage and publication warnings include `REPORTED_CORPORATE_ACTIONS` when applicable, retained on later event-free refreshes. A first reported-action warning on an otherwise identical series is a quality-only revision; retrieval timestamps or repeated observations alone are not revision changes. The legacy action refusal and historical correction share `ACTION_RECONCILIATION_REQUIRED` for compatibility; `error.details.reason` distinguishes `reported_action_policy_refusal`, `unsupported_action_type`, and `historical_hash_changed`.

New symbols use the configured US daily regular-session grid until provider metadata resolves actual exchange. Known symbols freeze their published exchange. Nasdaq uses the same XNYS-based regular-session calendar proxy; the `SHARED_US_REGULAR_SESSION_CALENDAR` warning records that limitation, not independent Nasdaq calendar verification. XNAS instruments, mappings and sessions are published using the actual XNAS exchange key. No ticker remapping or cross-exchange stitching. Unknown action coverage does not qualify for strict simulation/forward returns; the separate S3/S4 opt-in policy is owned by those services. No paid fallback, storage/redistribution rights claim, or complete historical adjustment reconciliation. Review data usage rights before approved live tests.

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
python -m pytest -q tests/test_domain.py tests/test_refresh.py tests/test_yahoo_mock.py tests/test_v04_policy.py tests/test_v04_api.py
python -m compileall -q src tests
```

The lead's original root runner (PowerShell) remains unchanged: `./scripts/start-local.ps1`, `./scripts/test-all.ps1 -Scope Database -InstallDependencies`, then `./scripts/test-all.ps1 -Scope All`. The original `tests/integration/test_postgres.py` is preserved. The new live refresh case expects GOLD baseline publication and uses `MARKET_TEST_DSN`, `MARKET_TEST_URL` (default `http://127.0.0.1:8001`). The extra direct repository revision/concurrency test requires its own freshly migrated disposable database with **no live worker**, provided as `MARKET_V03_DISPOSABLE_DSN` (market_runtime). In the service environment run `python -m pytest -q tests/integration/test_v03_disposable.py -ra`. Never point the disposable test at a shared/integrated or production DB. Do not run online provider smoke without explicit access/rights approval. See QA record for blocked tests, dependency record, and lead requests.

For the v0.4 synthetic Yahoo publication gate, run `python -m pytest -q tests/integration/test_v04_disposable.py -ra` using the same dedicated migrated `MARKET_V03_DISPOSABLE_DSN`, with no worker. It checks policy-only revision changes, mixed XNYS/XNAS, repeat/no-op, append, old-value replay, changed-price and concurrent stale-parent refusal. No live Yahoo network call is made. The lead must add these selectors to the unified QA runner and coordinate S2/S3/S4 acceptance.
