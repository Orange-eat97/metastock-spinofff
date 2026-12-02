# S1 market data v0.4 — candidate QA and integration handoff

**Disposition:** offline-tested implementation candidate. Database/API/full dependency gate blocked. No remote branch creation, push, PR or merge. Suggested feature branch `v04/s1-market-data` after authorization.

## Baseline and scope

- Exact required remote baseline: `193b70fa27276ae2d0b72c2a9883bdf13021bb79` (`v03/integration`). Read both v0.4 handoffs, v0.2/v0.3 shared/S1 specifications, v0.3 acceptance report, S1 README and historical QA, source, SQL migration and integration tests. The lead's 307 distinct passed tests and live v0.3 evidence are historical, not this run's results.
- `git ls-remote https://github.com/Orange-eat97/metastock-spinofff.git HEAD` failed DNS resolution. Authenticated GitHub read verified the baseline tree and file contents. The local scratch snapshot was reconstructed from previous source ZIP + v0.3 patch + exact baseline deltas; all 18 relevant reconstructed source, test and documentation blobs independently matched their remote hashes, including `001_market.sql`. The original JUnit XML was restored from its artifact. The existing `test_postgres.py` was inspected remotely but not copied into scratch; it is untouched and not part of the patch. No local Git checkout of the actual remote commit; scratch commit is not a real remote descendant. Apply patch to the exact baseline/worktree, not the original individual branch.
- All changed files confined to `services/market-data/`. No migrations, changes to v1 SQL view definitions, privileges, adjustments, action accounting, new libraries, provider fallback, root runner edits or changes to other services. No actual vendor data downloaded, no UAT data or credentials in the patch. No network provider access attempted.

## Incremental implementation

1. `action_policy.py` canonicalizes strict default without adding a hash field; validates Yahoo-only opt-in, finite nonnegative fields and supported types; adds bounded job observation diagnostics. Initial refusal and changed prices retain the old error code but have distinct structured reasons.
2. `providers.py` resolves exact Yahoo NYQ/NMS/NGM/NCM metadata, retains original download flags/basis, and permits well-formed reported dividends/splits only under opt-in. Unknown columns or nonzero capital gains fail closed. Nasdaq uses existing US regular-session calendar proxy with explicit warning, not independent Nasdaq calendar verification. No change to trusted fixture bars.
3. `refresh.py` freezes known exchange, or an unresolved exchange and candidate grid for new Yahoo symbols. Old pending plans retain their fixed exchange. Frozen logical request and parent/overlap anchors preserved. Prior action warning travels with the plan, independently of new observed action counts.
4. `planned_ingest.py` validates metadata, resolved exchange, grid, requested ranges, action observations and canonical bars before staging. Yahoo malformed/incomplete results fail the entire planned ingestion; fixture/CSV retain baseline behavior. No worker or staging code replacement: the existing worker calls `execute_plan`, and `stage` still canonicalizes bars. Private scope and quality JSON hold bounded diagnostics (global maximum 20 sample events, counts by symbol/type, truncation); public coverage warnings remain separate from any action ledger.
5. `repository.py` checks provider mappings across exchanges, preserves historical warning on incremental and no-op publications, allows a first warning-only revision, rejects changed historical hashes regardless of mode/partial flag, guards conflicting Yahoo exchange identities and uses the unchanged atomic revision-head lock. Old request hash admission occurs before planning. New provenance warning is additive; per-instrument coverage is authoritative. No new action table writes. `api.py` exposes `provider_limits.yahoo.action_policies` and `exchanges`, preserves legacy scalars and v0.3 refresh capability; package/API implementation version 0.4.0.
6. The old provider test that treated NMS as unsupported initially failed, as expected under the new contract. It now rejects PCX instead; new separate positive tests cover NMS, NGM and NCM. No removal of unsupported-identity, strict action-refusal or malformed data assertions.

## Actual environment and dependency checks

Available Python 3.13.5 (not target 3.12), pandas 2.2.3, exchange-calendars 4.13.1, FastAPI 0.128.2, Pydantic 2.13.5, uvicorn 0.48.0, pytest 9.0.2, HTTPX 0.28.1. Target direct pins unchanged (only package version bumped); psycopg[binary] 3.2.9 and optional yfinance 0.2.66 absent. No Docker, `psql`, PostgreSQL server or Python 3.12 executable found. No new third-party dependencies.

- `python -m venv --system-site-packages /tmp/s1-v04-venv` made a fallback 3.13 environment, **not an isolated target environment**. `/tmp/s1-v04-venv/bin/python -m pip install -e '.[test]' --timeout 3 --retries 0` failed fetching build dependency setuptools (DNS). `/tmp/s1-v04-venv/bin/python -m pip check` failed: supervisor 4.2.5 requires setuptools, not installed. These are environment/dependency blockers, not passed service installation or lock validation. Optional Yahoo installation and online smoke not attempted (not authorized).
- Offline tests used available packages via system Python. No fake psycopg module, mock DB substitute or weakened acceptance gate.

## Actual executed QA

| Command / gate | Actual result |
|---|---|
| Before edits: `python -m pytest -q tests/test_domain.py tests/test_yahoo_mock.py` | 21 passed in 0.57s |
| Before edits: original 3-file offline selector | Collection error: missing psycopg importing `test_refresh.py` |
| First post-change original domain/provider selectors | 20 passed, 1 failed (obsolete NMS rejection, intentionally amended; PCX rejection plus NMS/NGM/NCM success replace expectation) |
| `python -m pytest -q tests/test_domain.py tests/test_yahoo_mock.py tests/test_v04_policy.py` | 56 passed in 0.93s (21 retained/amended baseline + 35 new cases) |
| `python -m pytest -q tests/test_domain.py tests/test_refresh.py tests/test_yahoo_mock.py tests/test_v04_policy.py tests/test_v04_api.py` | 2 collection errors, missing psycopg for refresh and new API selector. No result for those selectors. |
| `python -m pytest -q tests/integration/test_v03_disposable.py tests/integration/test_v03_live.py tests/integration/test_v04_disposable.py -rs` | 3 skipped in 0.05s; no configured disposable or live DSN. Not passed. |
| Original integrated `test_postgres.py`, DB permissions/rollback, v0.4 direct disposable database publication, actual HTTP and worker replay, unified QA/E2E | Not executed (no DB/psycopg/stack) |
| Live Yahoo CVNA/NYSE/Nasdaq, actual new completed session refresh, downstream S2 multi-exchange/S3/S4 eligibility, fresh/clone upgrade and performance | Not executed; separate approval/environment and integration lead required. |

Offline evidence demonstrates synthetic 30-session NYSE and Nasdaq histories, exact unchanged price/bar hashes under policy opt-in, strict refusal, invalid action/metadata/session/price/volume refusal, bounded 20-event sample, historical warning carry-forward (without inventing events), candidate-grid mapping, known identity drift, old queued strict plan, overlap anchors, canonical logical request/hash distinction and GOLD fixture preservation. It does **not** prove SQL publication or real provider behavior. New disposable integration test exercises actual repository submit/publish path using mocked synthetic Yahoo responses, exact old-revision reads, warning-only revision, mixed exchanges/mappings/sessions, historical hash refusal, atomic no-op, append, same-key policy conflict, and concurrent stale parent. It was collected but skipped. API test checks the actual typed endpoint model, submission canonicalization and capability keys; blocked at collection.

Raw offline evidence: `qa/v04/baseline.xml`, `qa/v04/unit.xml`, `qa/v04/db-skipped.xml`, `qa/v04/full-collection.txt`, `qa/v04/install-attempt.txt`, `qa/v04/pip-check.txt`. These artifacts reflect local execution, not lead acceptance or provider data.

## Reproduce / integrate (lead-controlled)

```powershell
git fetch origin
git worktree add -b v04/s1-market-data ../quant-v04-s1 193b70fa27276ae2d0b72c2a9883bdf13021bb79
cd ../quant-v04-s1
git apply --check /path/to/s1-market-data-v04.patch
git apply /path/to/s1-market-data-v04.patch
git diff --check
cd services/market-data
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e '.[test]'
python -m pip check
python -m pytest -q tests/test_domain.py tests/test_refresh.py tests/test_yahoo_mock.py tests/test_v04_policy.py tests/test_v04_api.py
python -m compileall -q src tests
```

For an isolated migrated disposable DB **with no live worker**, configure `MARKET_V03_DISPOSABLE_DSN` for market_runtime, and run `python -m pytest -q tests/integration/test_v03_disposable.py tests/integration/test_v04_disposable.py -ra`. Use only the lead-approved integrated stack with `MARKET_TEST_DSN`, `COORDINATOR_TEST_DSN`, `MARKET_TEST_URL` for `python -m pytest -q tests/integration/test_postgres.py tests/integration/test_v03_live.py -ra`. Never use a live UAT DB for destructive/direct staging tests. Lead must add new tests to root runner, check actual API capability discovery and S2 coverage warnings by exchange, verify strict S3/C refusal and opt-in price-series results from separate synthetic producer fixture, and run approved online and upgrade acceptance. Do not merge to main. No claim of independent Nasdaq calendar, real-data parity, complete corporate actions, or full v0.4 acceptance.

## Patch validation

Python source/test compilation succeeded. The delivered patch applied to a second clean scratch worktree reconstructed from the same baseline blobs, and the available offline selector independently passed all 56 cases again (0.92s). Build-log whitespace was normalized for the committed text artifact; the failure output is otherwise unchanged. The patch is not a remote commit. The integration lead must still apply it to the exact remote baseline and execute the blocked gates.
