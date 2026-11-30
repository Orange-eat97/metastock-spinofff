# Market Data v0.3 — QA and integration handoff

**Disposition:** offline-tested candidate; live database and real-provider gate BLOCKED. No remote push or merge. No cross-service code changes.

## Provenance and constraints

- Normative integration SHA: `d7dd6bf23bb2e0b52cfa786c385f683b52eb599d` (`qa/local-integration-completion`). Read the v0.3 shared/S1 handoff from project ZIP and v0.2 shared/S1 specifications from the project ZIP. The v0.2 Git blob hashes were independently verified against `docs/specifications` at that SHA (`9ac2aef35a8b2fab16cdb38cd3f6bb00ce67ed41`, `8c6a065393cfa6cc4ca046b531e30ac3561d9d55`).
- Read the exact baseline tree and integration migration/test through authenticated GitHub read access. Direct Git clone failed: `Could not resolve host: github.com`. No complete local checkout of the integration commit was possible. All ten available non-migration S1 files from the prior source ZIP matched the baseline Git blobs exactly, including all six existing Python modules and unit tests. The older ZIP's migration differs from the integration commit (coordinator grants); it is intentionally NOT included or modified in the patch. Existing baseline integration test is also intentionally untouched. Patch paths are relative to repo root; use the accepted integration commit, not an older service branch. Local scratch Git snapshot was only a diff-generation aid, not the integration commit or a real descendant.
- No approved online Yahoo access or data rights confirmed. No online calls. No subscription, fallback, bulk vendor data, or credentials committed. No remote Git mutations.

## Increments

1. Provider integrity: explicit verified exchange metadata, daily timestamp/calendar checks, bounded transient retries (3 attempts, 1/2-second backoff), no rate-limit retry/circumvention, explicit empty/partial/schema/auth failures; conservative action refusal and unverified basis. Mock responses, not the actual yfinance package.
2. Pure refresh planner: injected aware UTC clock, completed-session default end, configurable backfill, gap + reconciliation ranges, bounded 252-session requests; preserve known scopes, explicit bounds, parent and request hash. Yahoo overlap anchors protect against changed historical scale. No provider network required for planning.
3. Durable integration candidate: serialize logical idempotency key admission in transaction before resolving relative dates; freeze private JSON plan with source/basis/parent/ranges; batch coverage and active date reads; stage exact ranges, distinguish requested missing sessions, preserve existing atomic head lock and interval updates, reject stale planned parent; summary new/corrected/unchanged counts. Legacy jobs with explicit dates can replay; v0.2 jobs that resolved omitted defaults before hashing cannot reliably recover original omitted-vs-explicit intent. No migration or public view changes.
4. Added real PostgreSQL tests for same-key next-day replay, initial/append/correction/no-op, old revision values and row counts, stale planned parent and concurrent publication, and live GOLD refresh/replay. Existing tests unchanged. These new DB tests are unexecuted except collection/skip.

## Actual QA record

Environment: Linux container, Python 3.13.5 (not target 3.12). Installed exchange-calendars 4.13.1, pandas 2.2.3, pytest 9.0.2, FastAPI 0.128.2, Pydantic 2.13.5, uvicorn 0.48.0, httpx 0.28.1. psycopg and yfinance missing. `python3.12`, `psql`, `docker`, `pwsh` not available on PATH. No configured disposable/integrated DSN. Direct Git clone unavailable as above. `python -m pip check` found an unrelated pre-existing global environment incompatibility: moviepy 2.2.1 requires pillow<12.0,>=9.2.0 but pillow 12.3.0 installed. This was not repaired or represented as service-environment validation.

| Command (from service directory) | Result |
|---|---|
| `python -m pytest -q tests/test_domain.py` before editing | 7 passed in 0.63s |
| `python -m pytest -q tests/test_domain.py` after first changes | 7 passed in 0.60s |
| `python -m pytest -q tests/test_domain.py tests/test_refresh.py tests/test_yahoo_mock.py` initial expanded suite | 27 passed in 0.73s |
| `python -m pytest -q tests/test_domain.py tests/test_refresh.py tests/test_yahoo_mock.py --junitxml=/tmp/s1-v03-unit.xml` final | 28 passed in 0.75s (7 baseline + 21 new) |
| `python -m pytest -q tests/integration/test_v03_disposable.py tests/integration/test_v03_live.py -rs` | 2 skipped, 0 passed; required DSNs absent |
| `python -m compileall -q src tests` | success; syntax only |
| Existing `tests/integration/test_postgres.py`, root `-Scope Database`, root `-Scope All`, Docker build, target Python 3.12 dependency install, pinned yfinance adapter smoke | NOT RUN: dependencies/stack/checkout unavailable |
| Online smoke, downstream S2 real screen, storage/performance/EXPLAIN, full permission and process-outage regression | NOT RUN |

Offline tests check exact range example: known coverage July 1–August 2 2024 with July 3 missing and last session new => July 3 only plus July 22–August 2 (10 sessions); no full history network fetch. Unit tests explicitly test next-day logical replay function, DST/early-close and holiday, mock request flags and inclusive end conversion, malformed/empty/partial data, unsupported identities, retries and refusal. Actual DB replay/range and historical values require the new live tests. No actual old/new revision evidence beyond baseline acceptance report and unexecuted assertions is claimed.

## Dependency register

| Package | Version | Purpose / licence | Evidence |
|---|---|---|---|
| FastAPI | 0.128.2 | HTTP / MIT | installed, API integration not run |
| Pydantic | 2.13.5 | typed requests / MIT | installed, API integration not run |
| uvicorn | 0.48.0 | ASGI / BSD-3-Clause | installed, startup not run |
| psycopg[binary] | 3.2.9 | PostgreSQL / LGPL-3.0 | baseline pin unchanged; unavailable here |
| exchange-calendars | 4.13.1 | NYSE sessions / Apache-2.0 | actual offline calendar tests |
| pandas | 2.2.3 | existing transitive dependency, now direct pinned for provider frame validation / BSD-3-Clause | actual offline mock tests; Python 3.12 resolution pending |
| yfinance | 0.2.66 (optional) | adapter / Apache-2.0 | baseline pin unchanged; unavailable; mock only |
| pytest, httpx | 9.0.2, 0.28.1 | tests / MIT, BSD-3-Clause | offline pytest executed; HTTP smoke not run |

Licences above are dependency metadata/background, not legal advice or a distribution review. No new provider library. pandas was already installed transitively and is now declared explicitly; pin chosen to match tested local version. No verified transitive lockfile or image digest; generate/verify in target venv rather than using this container's unrelated global freeze. Record `pip freeze`, `pip check`, actual image/base digest and yfinance version during lead verification. Replacement path stays provider adapter + canonical staged records, not cross-service imports.

## Lead actions / remaining blockers

- Apply patch to exact integration SHA; run original and new live suites. Root offline runner currently selects only `tests/test_domain.py`; add the new two unit files to lead-owned runner, and separately schedule `MARKET_V03_DISPOSABLE_DSN` on a dedicated migrated DB without worker. Preserve prior QA artifacts. The root DB runner will collect the new live test; the disposable suite is intentionally opt-in.
- No schema migration needed for this increment; preserve accepted 001 and its role grants. Validate real SQL, no private/consumer writes, rollback and staging isolation, independent read with S1 off. Enable public `refresh` capability only after passing offline and PostgreSQL tests. Until then `refresh_preview` is true, `refresh` is false. Review coordinator behavior for explicit preview use during QA; no coordinator changes here.
- Provider scope deliberately restricted to XNYS with explicit metadata. Actual pinned Yahoo metadata/API behavior, retry classification (including curl backend exceptions), rights, real availability and dependency build are unverified. Stable identity remains provisional; equal metadata cannot detect every ticker reuse. Historical action data is refused, not ingested. No full affected-history reconciliation; changed Yahoo historical hashes fail closed (including ordinary corrections). Initial retrospective Yahoo history and later unseen corporate actions may still have unknowable vendor basis; not eligible for strict simulation. Existing Yahoo series without mapping require human review; no automated migration or mixing.
- Refresh planning uses batched DB reads, but existing publication still uses per-row SQL and full coverage calendar checks; no performance/scale claim. Request/summary hard byte limits, fully bounded staging, worker fencing and orphan recovery hardening, full lifecycle/suspension mapping, explicit deletion, data-rights review and transitive dependency lock remain outstanding. No changes to financial semantics or S3/S4 gates. The existing partial publication mechanism is opt-in; failed Yahoo provider and action/rescaling refusal cannot be overridden by allow_partial.
- Approve a separate optional Yahoo Compose build configuration before live smoke; no root changes in this patch. Verify 3 explicit permitted NYSE symbols/30 completed sessions and then 10–20 explicit symbols/sufficient warmup through S2, documenting actual results. If unavailable, record BLOCKED. Alpaca remains a proposal only.
