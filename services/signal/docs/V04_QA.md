# S2 v0.4 P0 development checkpoint

Baseline: `193b70fa27276ae2d0b72c2a9883bdf13021bb79` (v03/integration).
Scope: `services/signal/` only. No remote branch creation, pushes or merges.
No new numerical functions, semantics versions, dependencies, migrations or
public SQL columns. Implementation version advances to 0.4.0; explorer-1/2
registry, evaluator, canonical strategy/hash and price basis semantics unchanged.

## Source and publication

Reviewed the v0.4 S2/shared handoffs, v0.2/v0.3 specifications, baseline source,
lead's V03_ACCEPTANCE_REPORT and `qa-artifacts/v0.3/unified-green/offline-s2.xml`
(blob ce563ea9b941d4f292bd839bd20396a0f4d1460f). Original RAG validator and
relevant cards inspected at 34928954d9f4bb0eb9ce98f6df577be88b5a99d2.

S1 already publishes source in its public daily OHLCV and coverage views;
S2 previously checked basis but not source. New reads compare both against the
same pinned coverage row. Unknown action coverage and reported corporate actions
are not rejection criteria; no price normalization or adjustment is performed.
Missing expected bars and zero volume retain the existing S2 behavior. Coverage
row IDs and source/warning shape are checked, not silently coerced.

New `signal_read.signal_runs_v1.coverage[<instrument_id>].market` JSON object
contains source, action_coverage, calendar_status and exact upstream_warnings.
Existing counts and input_basis remain unchanged. Existing `warnings` array
keeps legacy flags and adds sorted deduplicated producer codes, propagated to
the job envelope and screening manifest/summary. Old stored rows remain unchanged;
consumers must tolerate absence of the new nested object on old runs. No migration,
new grant, upstream HTTP or private-table access. The existing public SQL views
are sufficient. Producer warning codes do not certify that a series is point-in-time.

## Generator preparation and numerical QA

The 50-name mapping remains 35 implemented targets, 13 deferred, 2 optional
unimplemented, plus previously documented extras. Added deterministic descriptors
for both registries, ordered AST argument shapes, literal constraints, exact
engine targets, and per-target historical JUnit test node evidence. No card IDs
invented; aliases are not executable names. Engine behavior tested with TA-Lib
0.6.8 in the v0.3 lead's 106-case run is not proof of MetaStock mapping parity.
The original agent-local pending flags are reconciled only for those tested
engine targets; all independent parity claims remain unverified.

Seven UAT Strategy payloads and five unsupported-expression rejection examples
in `examples/v04-uat-strategies.json`. Synthetic 340-session oracle fixture
includes final-session SMA50/SMA200 cross, RSI recovery, gap reset and future
perturbation tests against direct TA-Lib calls and manual Boolean/event oracles.
A separate real disposable fixture adds XNYS/XNAS unverified series, reported-action
warning, 100→50 price move, zero volume, gap, corrected revision and deliberately
mixed basis/source. Original symbols and oracles are preserved; fixture schema
adds the source field already present in production. Real integration test
registers all seven examples, replays old revision, checks downstream provenance,
exact screening and failed-run invisibility. These backend-dependent tests are
written but NOT executed here.

## Actual execution evidence

Direct repository clone failed DNS. Reconstructed relevant files using GitHub
connector blob content and the previous v0.3 diff; verified original changed
file blob hashes and executable subset files against exact baseline. This is a
local partial source reconstruction, not a full clone or a Git commit descended
from upstream. The delivered diff is based on the matching preimages and must
be applied from the real exact baseline. No remote objects were written.

Runtime Python 3.13.5, NumPy 2.3.5, pytest 9.0.2, installed Pydantic/FastAPI,
no Python 3.12, TA-Lib, psycopg, psql or Docker. A separate empty venv was created;
`pip install -r requirements.lock` failed to locate NumPy 2.2.6. `pip check` in
that empty environment is not pinned acceptance. Host pip check failed on
unrelated preinstalled dependencies (see actual log).

- Before edits: 71 baseline executable reference/model/registry tests passed.
- After edits: see `docs/qa/v04/executable-subset.txt` and JUnit XML for current
  executed subset, including all 71 prior cases, new mapping/hash/validation and
  query-shaped market provenance/three-symbol tests. No mocks replacing TA-Lib
  or psycopg. The preexisting reference SMA test backend and query-shaped stand-in
  are used only in explicitly local unit tests.
- Full `pytest -q tests/unit tests/contract` attempt on the partial reconstruction
  stopped at collection (TA-Lib and unmaterialized API routes; four errors;
  missing baseline files also mean this is NOT a complete selector run).
- `pytest -q tests/integration` attempt stopped at collection (psycopg missing;
  two errors on reconstructed/new suites). No actual PostgreSQL role or replay
  execution, no skipped cases counted as pass. No integrated DB/volume touched.
- Independent TA-Lib fixture, HTTP discovery comparison, real DB test, full
  integrated regression, upgrade, real UAT/provider test and benchmarks unrun.
- No licensed independent MetaStock reference available. Parity not run.

## Reproduction from the actual Git checkout (lead-controlled)

After approval, create local branch/worktree from the exact baseline; use the
portable diff with `git apply --check` then `git apply`. In services/signal:

```powershell
py -3.12 -m venv .venv-v04-s2
.venv-v04-s2\Scripts\Activate.ps1
python -m pip install -r requirements.lock
python -m pip check
$env:PYTHONPATH='src'
python scripts/build_function_manifest.py --check
python -m pytest -q tests/unit tests/contract --junitxml=unit-contract.xml
# Prepare a NEW signal_test database with role/bootstrap/migration/updated fixture
# per tests/integration/README.md; set SIGNAL_TEST_RUNTIME_DSN and
# SIGNAL_TEST_CONSUMER_DSN for that disposable database only.
python -m pytest -q tests/integration --junitxml=disposable-s2.xml
```

Do not execute against existing user DB or active UAT. Lead should archive
logs under qa-artifacts/v0.4/S2/<run>/ and run unified tests. No changes to root
scripts or other service paths. Contract freeze still required before exposing
`POST /v1/strategies/validate`; pure implementation supplied, see proposed contract.

## Independent MetaStock comparison protocol (not run)

Use a licensed independent MetaStock export from the same pinned input OHLCV,
exchange sessions/time zone, source and basis, identical warmup history,
parameters/formula and documented seed conventions. Align by instrument/session
and strategy version, compare individual finite indicator series with stated
absolute/relative tolerances, distinguish missing/warmup/undefined from false,
then compare decisions exactly; report near-threshold discrepancies and rounding
and seed differences separately. Export the actual input bars and engine output
rows via read-only public views, retaining revision and backend metadata. Use
the existing UAT CSV format in the lead workflow when provided; its exact CSV
headers/sample were not present in the supplied files or baseline tree, so no
new competing format or unverified compatibility claim is made. Keep raw user
UAT or provider exports local and out of commits. No comparison of engine to
itself is claimed as parity.

## Open items for the integration lead

Freeze validation response schema/name and route activation; clarify existing
UAT CSV columns; run all blocked tests in pinned environment including real
source/basis consistency and regression against original v0.3 state. No full
P0 acceptance or numerical MetaStock equivalence claim at this checkpoint.
