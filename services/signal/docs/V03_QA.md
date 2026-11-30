# S2 v0.3 incremental handoff and QA

## Authority and repository scope

Target integration baseline `d7dd6bf23bb2e0b52cfa786c385f683b52eb599d` (`qa/local-integration-completion`). Read v0.3 `00-LEAD-AND-SHARED-CONTRACT.md`, `02-S2-SIGNAL.md`, and the v0.2 S2/shared specs at that exact commit. Read relevant original RAG validator and cards at `34928954d9f4bb0eb9ce98f6df577be88b5a99d2`.

Direct Git clone failed DNS resolution in this environment. Read GitHub commit tree and blobs through the authorized read-only connector, and reconstructed the relevant local baseline subset with exact Git blob hashes. This is **not a full checkout or an actual branch descended from that commit**. The delivered patch uses the verified baseline file content and must be applied to the real integration commit. No remote refs, main, old individual service branches or external repositories were modified. No production databases, online data, or paid services accessed. No cross-service code, migrations, SQL view definitions, role grants, lockfile or market-data reader changed. Existing `postgres.py` already passes canonical AST to evaluation and persists semantics version, TA-Lib version/settings, build, dependency digest, initialisation and revision; no schema change is needed. NumPy version is pinned by the existing lock digest, not a separate new manifest key. Dependency parity is not verified in this runtime.

## Implementation increments

1. Verified exact baseline reference tests (10 passed); froze v1 registry SHA-256 `1f040d7cc9e3697316d14987504fa7fe3a9c2b65aecc13341f80f5c51f74f11c` and example strategy SHA-256 `b8a39d547a143766421271cde00dd21f0be0943385fa1d886ddf51d92f1dfe8a` with reference numerical outputs. Additive registry selection through AST validation, API model/discovery, and evaluation of stored semantics. Baseline default discovery shape preserved. Compatibility run: 12 passed.
2. Extended allowlisted TA-Lib adapter, with explicit new names and output selection; NumPy math/event operations and minimal Wilder smoothing recurrence. Same expected-session grid, strict unknown and existing public row shapes. Reference/causality tests: 67 passed.
3. Added Pydantic version model tests, exhaustive registered TA-Lib dispatch/abstract lookback/causality tests (blocked locally), HTTP and disposable DB mixed-version replay tests (blocked), original-name mapping and five validated translated strategy examples. Final executable subset: 71 passed, 0 failed, 0 skipped. `compileall` passed for reconstructed source/tests (syntax only).

## Reproduce on an actual checkout

First run baseline suites before applying patch, then rerun the same commands on the v0.3 branch. From `services/signal`, with a dedicated Python 3.12 environment, using the accepted dependency lock:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip check
python -m pytest -q tests/unit tests/contract --junitxml=s2-unit-contract.xml
# Only on a fresh, separate disposable PostgreSQL 17 cluster/DB (signal_test).
# Follow tests/integration/README.md and set the two role-specific DSNs.
python -m pytest -q tests/integration --junitxml=s2-disposable.xml
```

Windows equivalent: `py -3.12 -m venv .venv`; `.venv\Scripts\Activate.ps1`; same pip/pytest commands. Never point disposable tests at the integrated cluster. The root unified suite, fresh/upgrade integration, offline service outage/recovery and real-data benchmarking belong to lead.

Local subset command actually executed, from `services/signal`:

```bash
PYTHONPATH=src python -m pytest -q tests/unit/test_expressions.py tests/unit/test_v03_compat.py tests/unit/test_v03_events.py tests/unit/test_v03_models.py tests/unit/test_v03_examples.py --junitxml=/tmp/s2qa/local-unit.xml
python -m compileall -q src tests
```

## Actual results (local authoring runtime)

| Suite | Status | Evidence |
|---|---|---|
| Baseline reference tests | PASS — 10 passed | `qa/v03/baseline-reference.txt` |
| Baseline full unit + contract | BLOCKED — collection error, 0 executed by this invocation | missing `talib`, `psycopg`; `baseline-full.txt` |
| Baseline DB | BLOCKED — collection error, 0 executed | `baseline-db.txt` |
| v0.3 executable reference subset | PASS — 71 passed, 0 failed/skipped | `v03-reference.txt`, `local-unit.xml` |
| v0.3 full unit + contract | BLOCKED — 4 collection errors, 0 executed by this invocation | `v03-full.txt` |
| v0.3 disposable DB suite | BLOCKED — 2 collection errors, 0 executed | `v03-db.txt` |
| Syntax compilation | PASS — `compileall`, not runtime evidence | command above |
| Pinned dependency install | BLOCKED — no TA-Lib distribution accessible | `install-attempt.txt` |
| Host pip check | FAIL — unrelated preinstalled MoviePy/Pillow conflict | `host-pip-check.txt`; not service venv |
| Docker build, upgrade, root unified regression, real market screening and benchmarks | NOT RUN | no Docker/DB/complete checkout/approved provider available |

Actual local versions: Python 3.13.5, NumPy 2.3.5, pytest 9.0.2, Pydantic 2.13.5 and FastAPI 0.128.2; not the accepted pinned Python 3.12 environment. TA-Lib/psycopg unavailable. Attempted `python -m pip install --disable-pip-version-check --timeout 2 --retries 0 'TA-Lib==0.6.8' 'psycopg[binary]==3.2.10'` failed. No dependency mocks, skips or fallback substituted for blocked tests. Native TA-Lib lookbacks, zeros, Windows/Linux wheel compatibility, full versioned API and persisted replay must be verified. No performance or MetaStock parity claim. No genuine release acceptance yet (Gate C remains OPEN).

## Lead interface notes / decisions

- No required cross-service schema, migration or HTTP breaking changes. Coordinator can continue registering `explorer-1`; explicit `explorer-2` strategies are accepted and `/v1/functions?semantics_version=explorer-2` discovers new names. Verify existing coordinator and S3/S4 contracts using integrated tests.
- Conservative TA-Lib period lower bounds: WMA/TRIMA, AROON, ADX, +/-DI and WILLR >=2; variance and Wilder allow n=1 (0 variance / identity); stochastic SMA slowing/D periods 1–2000. TA-Lib zero-range behavior expected zero, test pending. No changed existing indicator units, null policy or price-basis restrictions.
- ATAN uses explicit `atan2(y,x)` radians, sin/cos take radians; original cards did not establish units. Stochastic main K uses explicit D period; D=1 matches desired K-only warmup. Aliases are metadata, not parser entry points. Event history resets on unknown condition, not unrelated non-event value; missing selected value remains unknown. Wilder implemented minimal recurrence because no direct existing generic library kernel established. See compatibility mapping.
- 35 original names have implementation targets, but library acceptance remains blocked. 13 deferred names, 2 optional spikes unimplemented. Round and candlestick pilot deferred. No new dependency or optional library install, no RAG calls.
- On a clean real checkout, verify patch scope and exact SHA, run baseline before applying, then apply local patch/commit on `v03/s2-signal` and execute the full suites. Integration lead must also replay a strategy physically stored by v0.2 after upgrade, not just the included v0.3 mixed-version worker restart test. Do not push/merge without user approval.
