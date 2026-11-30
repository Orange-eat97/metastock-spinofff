# Signal / Explorer Service (S2)

Implementation of the v0.2 Signal and shared handoff, semantics explorer-1.
Independent service; only published market SQL views are read. No S1 HTTP,
provider, backtest, evaluation, formula translator or RAG dependencies.

## Local setup

Requires Python 3.12 and PostgreSQL 17, with the shared infrastructure role and
market-view migrations already applied. The branch started with only a root
README; this service does not create the production database or other services.

    cd services/signal
    python3.12 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.lock
    pip check
    export PYTHONPATH=src
    # Run the migration with the signal_owner connection, not the runtime:
    psql "$SIGNAL_OWNER_DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/001_signal.sql
    # Set SIGNAL_DATABASE_URL to a non-owner signal_runtime connection.
    uvicorn signal_service.api.routes:app --host 127.0.0.1 --port 8000 --workers 1

Windows: activate .venv with the platform-specific command and set environment
variables in PowerShell. Do not commit connection URLs. The migration requires
signal_owner, signal_runtime, backtest_runtime, evaluation_runtime,
coordinator_runtime roles provisioned by the infra agent; role names are an
integration assumption. Infrastructure must grant signal_runtime SELECT/USAGE on
the six required market read views and no market private access. The S2
migration creates only S2 schemas and consumer grants. Run once on an empty S2
schema. Do not rerun against an existing deployment without a migration plan.

Container: docker build -t quant-signal:0.2.0 . ; run on the private Compose
network with SIGNAL_DATABASE_URL injected. Publish optional host port on
127.0.0.1 only. One process per service, one advisory-lock-owned worker;
up to three HTTP connections plus one worker connection per process.
Set SIGNAL_BUILD_ID to the immutable build commit in deployment.

## API

OpenAPI is served by FastAPI at /openapi.json and /docs. Job commands wrap
payload in request_id UUID and idempotency_key (1–128 chars).
POST /v1/strategies, /v1/signals, /v1/screenings returns 202 for a new/active
job, 200 on terminal replay. GET /v1/runs/{run_id} or
/v1/runs/by-key?operation=signals&idempotency_key=... for recovery.
Poll with backoff until succeeded/failed. A disconnected client does not
cancel the job. A failed run requires a new idempotency key.
GET /v1/functions, /v1/strategies, /v1/strategies/{version_id},
/v1/screenings/{id}/summary, /v1/version, /v1/capabilities, /health/live,
/health/ready. No bulk result arrays over HTTP.

Example: POST the JSON in examples/register.json, then use the returned
strategy_version_id in the following signal payload (replace UUID and revision
with actual published IDs). Use unique transport keys for each operation.

    {"strategy_version_id":"<uuid>","market_revision":1,
     "instrument_ids":[1,2,3],"start_date":"2025-01-03","end_date":"2025-01-03","diagnostics":true}

After success, screen payload:

    {"signal_run_id":"<uuid>","as_of":"2025-01-03","sort_output":"close","descending":true}

Read detailed rows through signal_read published SQL views, using the
screening_run_id or signal_run_id and explicit columns. See SQL_CONTRACT.md.

## Semantics and limitations

TA-Lib wrapper 0.6.8 is the proposed pinned backend; compatibility=0 and
unstable periods EMA/RSI/ATR=0. No automatic fallback. Fixtures freeze expected
SMA/EMA/RSI/ATR/ROC/MACD/Bollinger outputs, including TA-Lib flat RSI=0
(expected, not verified in this environment). MACD line/signal/hist use the
common TA-Lib MACD lookback and seeds, not separate EMA subtraction.
Numeric periods are integer literals 1–2000 except EMA, RSI, Bollinger and
MACD periods require >=2; lag 0–2000. Bollinger multiplier positive <=2000.
Single-period SMA/min/max/sum identity and std=0 are implemented directly
to avoid TA-Lib period-one restrictions. ROC denominator zero -> unknown.
Each instrument is evaluated independently from earliest published applicable
coverage, including missing expected sessions. No forward fill, future references,
or dynamic dispatch of arbitrary names. Every node is masked on missing bars.
Explicit exit may be unknown independently of entry. Boolean diagnostics use
AST paths such as entry.args.0; numeric outputs are named JSON fields.
Input basis maps instrument ID strings to market price basis; screening rank is
persisted as additive sort_rank. Calendar and known data gaps remain explicit.
No actual MetaStock syntax compatibility or performance claim.

## Test commands and verification status

    pytest tests/unit -q
    pytest tests/contract -q
    pytest tests/integration -q

See tests/integration/README.md for disposable database and real-role setup.
Unit reference fixtures and backend golden expectations, API tests and
revision/permissions workflow tests are included. TA-Lib and psycopg were
unavailable in the authoring environment and package installation was blocked;
Docker and PostgreSQL were also unavailable. The lock is a proposed exact pin
list, not an empirically resolved or installed lock. No real TA-Lib, API or
PostgreSQL acceptance run is claimed. The upstream fixture is a minimal
contract stand-in; full S1/S3/S4 integration, worker-loss fault injection,
SQL type/schema completeness tests, performance benchmark and MetaStock
comparison remain open. Do not mark M3 accepted until those gates pass.
