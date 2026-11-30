# Quant Research Engine — S4 Evaluation Service

Implementation candidate for handoff v0.2 (`00-shared-contract.md` and `04-evaluation-service.md`). Independent FastAPI / PostgreSQL / NumPy service; A screening diagnostics, C forward-return event analysis, B hypothetical backtest metrics, compatible comparisons. No other service imports or HTTP calls; consumes published views only. No automatic optimization, portfolio analytics, benchmark, false baseline, recall, significance, RAG or live trading. See [metric dictionary](docs/metric-dictionary.md), [SQL contract](docs/sql-contract.md), [HTTP contract](docs/http-contract.md), [dependency register](docs/dependencies.md), and [verification](docs/verification.md).

## Layout and local operation

`src/evaluation/domain` pure calculations and comparison policies; `ports` interfaces; `adapters` SQL and durable job repository; `application` orchestration and worker; `api` typed HTTP boundaries. Owner migration creates private jobs/staging/manifests and published views. Private staging is invisible until final count validation and atomic success transaction. The DB session advisory lock prevents duplicate live workers; heartbeat is refreshed at symbol/batch and publication boundaries. A new lease marks abandoned running jobs failed, preserves pending jobs. One worker, four bounded connections; a stopped HTTP client does not cancel a job. Service shutdown waits for its active job.

From repo root:

```sh
cd services/evaluation
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements-test.lock
pip check
# Infra creates roles/schemas and publishes upstream contracts first.
# Set EVALUATION_OWNER_DATABASE_URL and EVALUATION_DATABASE_URL in shell (never commit).
psql "$EVALUATION_OWNER_DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/001_evaluation.sql
export PYTHONPATH=src
export EVALUATION_BUILD_ID=$(git rev-parse HEAD)
uvicorn evaluation.api.routes:app --host 127.0.0.1 --port 8004 --workers 1
```

Role naming convention chosen because repo had no bootstrap: `evaluation_owner`, `evaluation_runtime`, `coordinator_runtime`. Owner must have schema creation privileges and own the migration objects. Runtime must not have owner/DDL or superuser privileges; grant SELECT on S1–S3 public views from the upstream owners, USAGE on those schemas; coordinator sees evaluation manifest and comparison views only. Do not run migration as runtime. Root Compose/role creation belong to infra; this patch deliberately does not alter them.

Build image independently: `docker build --build-arg BUILD_ID=$(git rev-parse HEAD) -t quant-evaluation .`. Bind debug ports to localhost only and connect to the private DB network. Do not expose to the public internet. `GET /health/ready` checks only own DB/role/migrations. `/openapi.json` describes requests; poll run IDs or `/v1/runs/by-key` (see HTTP contract).

## Test and reproduce

```sh
python -m pytest -q tests/unit tests/contract
# Disposable PostgreSQL cluster, NOT a shared/dev data instance:
# Supply an admin connection string with TCP password auth for generated test roles.
EVALUATION_TEST_ADMIN_DSN='postgresql://.../disposable_db' python -m pytest -q tests/integration
for n in 100 500 1000; do PYTHONPATH=src python tests/benchmarks/forward_kernel.py --symbols "$n"; done
```

Integration fixture defines minimal synthetic upstream views, with revision 2 correction coexisting with pinned revision 1. It tests jobs, replay, comparison, read isolation and staging/orphan recovery with actual non-superuser runtime credentials when executed. It intentionally refuses existing service roles/schemas, changes public CREATE privilege and drops its fixture schemas/roles; use only a disposable cluster. It is not the lead-owned full cross-service golden fixture.

## Integration decisions requiring review

- Shared contract leaves `calendar_status` enum and precise coverage boundary unspecified. Recognize `verified`, `complete`, `known` as usable; unknown others fail closed. Latest known revision boundary is maximum published `coverage_v1.end_date` for same exchange, not per-symbol last observed bar. If S1 means something else, align before gate; cannot distinguish every ingestion truncation from right censorship without agreed boundary semantics.
- `signal_runs_v1.universe` assumed JSON array of bigint IDs; S2 `input_basis` retained verbatim plus S1 per-instrument basis map. S2 condition rows assumed Boolean (known numeric nodes excluded); an all-unknown numeric node cannot be distinguished from Boolean without a type column. Review with S2 before enabling numeric diagnostics.
- Comparisons are intentionally conservative: exact pack/metric version, compatibility fields and pinned inputs; strategy version may vary. Basis metadata is compared exactly, so changed universe/revision may be rejected when basis metadata also differs. No automatic normalization/ranking. Single changed dimension must be explicit and only one actual difference.
- Caps: 1,000 symbols, ten years, ten horizons, five comparison runs, 64 KiB POST. SQL batch 32 symbols, staging chunks 2,000 rows. Universe Pack C percentiles use PostgreSQL to avoid retaining all events in process memory; per-instrument metrics use NumPy. Missing-calendar population explicitly warned, unknown signal count unavailable if incomplete.
- Native stats retain original units/backend version (no guess at conversion); no optional baseline or benchmark; historical frequency optional and omitted. No cross-service changes, deletion, or data-provider integration.
- Runtime integration/permission tests, full image build, clean dependency installation and full upstream/coordinator acceptance are not verified in authoring environment. This is an implementation candidate, not a passed release gate.
