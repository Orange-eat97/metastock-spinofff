# S3 v0.4 P0 — opt-in price-series research

**Status:** local implementation candidate, partial QA. Not accepted, not deployed.
**Authoritative baseline:** `Orange-eat97/metastock-spinofff` commit
`193b70fa27276ae2d0b72c2a9883bdf13021bb79` on `v03/integration`.
**Feature branch:** `v04/s3-backtest`, created at the exact baseline with approval.
No implementation push, integration merge, main change, or modification of an existing UAT stack.
**Scope:** `services/backtest/` only. Source requirements: supplied
`00-INTEGRATION-README.md` and `03-S3-BACKTEST.md`; v0.2/v0.3 specifications,
accepted v0.3 regression evidence and `docs/qa/V03_ACCEPTANCE_REPORT.md` at the baseline.

## Implementation and compatibility

- The optional `execution.research_mode` is a literal `strict` (default) or
  `price_series`. Unknown values, including null, are rejected. The strict
  field is removed during canonicalization; old persisted payloads and config
  hashes remain identical. Explicit strict canonicalizes like omission. The
  opt-in mode stays in the durable payload and immutable execution config. The
  worker already validates persisted payloads rather than using a global switch.
- Preserve `execution_semantics=hypothetical-1` scalar and the old strict
  result. Candidate capability additions: `research_modes=["strict","price_series"]`,
  `execution_semantics_by_mode={"strict":"hypothetical-1","price_series":"hypothetical-price-series-1"}`.
  The existing `corporate_actions=false` is intentional: no action accounting.
  Do not advertise the new deployed capability as accepted until dependency and
  live tests pass. No schema or role changes, no new dependencies.
- Strict validation order and failure codes are unchanged. Only the verified
  action-coverage / action-free requirement and the supported basis allowlist
  differ for opt-in. Existing session, volume, OHLC, source, identity,
  currency, exchange, range and revision gates and v0.3 nullable-exit logic
  remain. The existing `backtesting.py==0.6.5` adapter and its Decimal ledger,
  fill policy, fixed quantity, independent capital, zero costs, target, exit,
  holding limit and terminal semantics are unchanged. No adjustment factors,
  split quantity conversion, dividend credit or action cash flow.
- Opt-in manifest `input_manifest.research_mode` and
  `input_manifest.instrument_inputs` (JSON object keyed by string instrument ID)
  preserve coverage fields, declared basis and source, calendar status, action
  row count/types, original producer warnings plus policy warnings, and rejection
  reason where applicable. `action_count` counts published action rows in-range;
  a zero is **not** proof of no actions (provider warnings can represent reported
  events without rows). `action_coverage` is the producer's value, not S3's
  certification; a verified value with incomplete interval still gets
  `UNKNOWN_ACTION_COVERAGE`. Source/metadata remain pinned; no recalibration.
- `instrument_results_v1` retains price_basis and warnings; for opt-in unavailable
  instruments, these are the observed declaration and warnings (where available),
  not an eligibility certification. No orders, fills, trades, equity or invented
  zero performance for unavailable instruments. Strict unavailable rows retain
  original null basis/empty warning behavior. Run warnings carry the two core
  policy codes, partial flag and applicable standard codes; complete producer
  warning arrays remain in manifest and instrument results. This bounds the
  HTTP summary without dropping underlying evidence. Unknown entry/exit
  warnings from the simulator continue to be recorded per instrument.
- `runs_v1` existing manifest records exact signal/strategy lineage, market
  revision, input provenance, implementation/build/backend and dependency
  digest, and selects the execution semantics from the persisted mode. No
  migration, grant, view, backend, worker or cross-service source changes.
  The build SHA and distinct semantics identify the candidate; existing
  implementation/package version and direct dependency pins remain unchanged.

### Eligibility

| Input | Strict | Opt-in price_series |
|---|---|---|
| Verified action-free raw/split-adjusted, complete valid history | Eligible | Eligible, hypothetical warnings |
| Unknown or insufficient action coverage | ACTION_COVERAGE_UNKNOWN | Eligible if all other checks pass; UNKNOWN_ACTION_COVERAGE |
| Action row in range, verified coverage | CORPORATE_ACTION | Eligible with REPORTED_CORPORATE_ACTIONS and no accounting |
| vendor_reported_unverified / vendor_total_return_adjusted, otherwise verified | UNSUPPORTED_PRICE_BASIS | Eligible as declared series, no conversion |
| Arbitrary basis | UNSUPPORTED_PRICE_BASIS (after coverage/action checks) | UNSUPPORTED_PRICE_BASIS |
| Missing bar, zero volume, invalid OHLCV | Existing quality failures | Same structural failure codes |
| Mixed basis/source, unknown calendar, unsupported instrument/exchange | Existing quality failures | Same structural failure codes |
| Signal grid/invalid status, mismatched revision/date range | Existing failure codes | Same failure codes |
| All unavailable | Failed job, no public rows | Same |

### Numerical oracles (expected, NOT new observed library results)

GOLD strict and separate action-bearing/unverified GOLD-shaped series with
`price_series`: initial 1000, entry at d1 close, buy 10 @11 on d2 open, d2
close 12, exit on d3 open @13, equity 1000/1010/1020, realised P&L 20.
A split-shaped research series 100/100/50: initial 2000, buy ten @100,
remain ten hypothetical units, final cash 1000, equity 1500, unrealised P&L
-500 and no closed trades. This does **not** describe real split shareholder loss.
The 20% close-based target on a buy @10 and close @12 may fill at 11.5
(+15% realised on those units), or 9 (-10%). No guaranteed target return,
no forced liquidation or fills beyond last session. All cases are asserted
against the existing library in the new contract tests; currently blocked
at import in this environment. A producer-shaped reader fixture actually ran
and showed unchanged GOLD OHLC values, independent entry/exit masks and these
policy warnings: PRICE_SERIES_HYPOTHETICAL, CORPORATE_ACTION_ACCOUNTING_NOT_MODELED,
UNKNOWN_ACTION_COVERAGE, REPORTED_CORPORATE_ACTIONS (when rows or producer warning
exist), RETROSPECTIVE_ADJUSTMENT (declared adjusted basis or producer RETROSPECTIVE),
plus original producer warnings. No claim of actual published equity yet.

### Fixed hash oracle (executed)

Input: signal UUID `00000000-0000-0000-0000-000000000014`, revision 1, July 1–3
2024, default execution. Request hash is canonical payload SHA-256 and config
hash is canonical execution SHA-256, exactly as in baseline.

| Mode | Request SHA-256 | Execution SHA-256 |
|---|---|---|
| v0.3/omitted/explicit strict | `71f43556658768f43be863c8b1ff6140729e9052ea0eece48a8da0b066c01e4b` | `90df7538845c272c5cd59a7d9b4b66674840fcc9dea2df94ca4600493c86052e` |
| price_series | `2f35f965ce2b1161765efcf990e295fd40cbca015d31da20a73d8eff84abba0f` | `b4f9240a3e5da1a5c389c92efd96df891fdb278c603842b85d2ae0c8d753970a` |

Old job replay-before-admission and persisted payload roundtrip pass in unit/
fixture tests. Real repository same-key conflict and persistence assertions are
blocked by psycopg import; real v0.3 stored job replay remains to be executed.

## Actual QA, scope and limitations

Direct Git access failed DNS. Relevant exact baseline files were retrieved via
GitHub connector and reconstructed in a local service mirror. `baseline-blobs.txt`
records 26 Git blob matches against the remote accepted tree. The mirror is NOT
an actual checkout/commit with the accepted parent. No test baseline source was
edited. The remote feature branch is a real branch at the specified parent.
Python 3.13.5, Pydantic 2.13.5, pytest 9.0.2 locally; approved 3.12 and pinned
backtesting/psycopg absent. Dependency installation failed, no Docker/psql.
Host `pip check` failed on unrelated moviepy/Pillow dependency mismatch;
accepted service-specific isolated environment/pip check not available. No
production library or database mock replaces actual acceptance. Mocked-port
and producer-shaped row fixtures exercise local control flow only.

| Selector/run | Pass | Fail | Collection errors | Skipped | Notes |
|---|---:|---:|---:|---:|---|
| Original unit suite before edits | 12 | 0 | 0 | 0 | actual |
| Original executable unit+reader before edits | 53 | 0 | 0 | 0 | actual |
| Complete unmodified baseline unit+contract mirror | 53 | 10 | 0 | 0 | all ten backtesting import failures |
| Initial red new tests on baseline | 5 | 46 | 0 | 0 | absent policy field |
| Initial green unit+reader | 104 | 0 | 0 | 0 | actual |
| Final executable unit+reader | 110 | 0 | 0 | 0 | actual, 57 new passes |
| Final full unit+contract | 110 | 25 | 0 | 0 | 19 backend import failures, 6 psycopg import failures |
| Partial local integration collection | 0 | 0 | 2 | 0 | existing permission test + new v0.4 module; no DB execution |
| Baseline v0.3 live replay module | — | — | — | — | four old cases not reconstructed/collected here; run on full checkout |

63 baseline unit/contract nodes plus 72 new = 135 total. 110 pass, 25 fail
before numerical or repository assertions. Nine intended live integration
nodes (five existing and four new) unexecuted; no skip conditions reached
in the two attempted modules. Compatibility spike failed importing backtesting.
Python compileall and patch checks passed. No real historical benchmark,
root integrated tests, online Yahoo test, cloned-volume upgrade, worker
termination, offline-upstream live replay, or independent MetaStock parity
executed here. v0.3 lead's 63 S3 cases and live recovery passed on approved stack;
this is historical baseline evidence, not a v0.4 test result. Full raw pytest
logs, JUnit XML, actual dependency diagnostic and hash oracle supplied separately.

## Reproduce on lead-approved isolated v0.4 stack

From exact baseline, after authorization to push or apply the candidate:

```bash
git switch v04/s3-backtest
git apply --check /path/to/s3-v04-price-series.patch
git apply /path/to/s3-v04-price-series.patch
git diff --check
cd services/backtest
python3.12 -m venv .venv
# activate the venv, or invoke its Python executable explicitly
python -m pip install -r requirements.lock
python -m pip install --no-deps -e .
python -m pip check
python -m backtest.compatibility
python -m pytest -q tests/unit tests/contract --junitxml=s3-v04-unit-contract.xml
# lead configures BACKTEST_DATABASE_URL and API URL on the disposable stack
python -m pytest -q tests/integration --junitxml=s3-v04-integration.xml
```

Do not rerun migrations on original v0.3 volumes. Use existing v0.3 resolved
inventory and isolated environments; do not substitute a dependency. In Windows
use `py -3.12` / isolated interpreter. Existing repo locks are direct pins, not
full resolved lock; preserve inventory and pip check from the lead's environment.
`BACKTEST_BUILD` should be actual candidate SHA. Root selectors may need the
lead to include the new nodes; do not alter root scripts from S3. Preserve
existing GOLD, existing v0.3 live replay/recovery and permission selectors.

### Live producer fixtures and worker tests (new opt-in selectors)

Use separate synthetic symbols and the S1/S2 owner publication paths; no fixture
writes with S3 runtime role, no direct use of other owners' private tables.
Supply `BACKTEST_DATABASE_URL` (runtime role) and `BACKTEST_URL` for the named
stack. Each fixture uses July 1–3 2024, verified calendar, USD equity, same
pinned published revision, valid consistent source/basis, entry [T,F,F], exit
[F,T,F] for eligible instruments. Both eligible instruments have the GOLD-shaped
bars but separate IDs from trusted GOLD. The fixture has exactly three symbols:

1. `action`: verified coverage across interval, known split/dividend row inside
   interval; declared supported basis, e.g. vendor_reported_unverified. Strict
   fails CORPORATE_ACTION, opt-in eligible. Include action warning if producer
   reports one. Do not label source adjustment as verified total return.
2. `unknown`: unknown action coverage and complete bars, declared
   vendor_reported_unverified, no action rows. Strict ACTION_COVERAGE_UNKNOWN.
3. `invalid`: unknown coverage, missing middle bar, complete expected calendar
   and S2 nullable missing-bar decision row. Opt-in MISSING_SESSION, no equity.

`BACKTEST_V04_FIXTURE` JSON: `{"signal_run_id":"<published UUID>","market_revision":123,"ids":{"action":101,"unknown":102,"invalid":103}}`
Use actual IDs. `test_real_worker_partial_price_series_and_policy_conflict`
submits strict (all unavailable), verifies no public partial rows, checks same
key/different policy conflict, submits relaxed, polls actual worker, asserts
2 succeeded / 1 unavailable and canonical GOLD arithmetic, per-instrument and
run warnings/provenance, no numeric results for invalid. It verifies capability
contract via actual API. The other live nodes require:

- `BACKTEST_V04_LEGACY_RUN_ID` + `BACKTEST_V04_LEGACY_KEY`: genuinely stored
  successful v0.3 GOLD job in a **cloned** upgrade volume. Replays omission and
  explicit strict, conflicts on relaxed with same key and proves old rows intact.
- `BACKTEST_V04_PENDING_RUN_ID`, `BACKTEST_V04_PENDING_KEY`,
  `BACKTEST_V04_PENDING_PAYLOAD` (JSON): lead stops only the disposable S3 worker,
  accepts opt-in job, records pending status, starts fresh worker. The test
  polls success, asserts stored config/semantics, same-key replay. Capture
  external process evidence; the test itself doesn't terminate a process.
- `BACKTEST_V04_REPLAY_RUN_ID`, `BACKTEST_V04_CORRECTED_REVISION`,
  `BACKTEST_V04_CORRECTED_INSTRUMENT`, `BACKTEST_V04_UPSTREAM_STOPPED=1`: lead
  records a successful price-series run on first fixture; S1 publishes a
  correction changing the selected eligible instrument's July 2 close 12→11
  while retaining old revision. Stop S1/S2 HTTP on disposable stack only.
  Verify pin, replay exact original canonical results and manifest, unchanged
  historical rows. Keep existing v0.3 worker-loss / permissions tests; repeat
  crash-after-stage test on opt-in using same fixture and explicit new-key retry.

All missing fixture environment variables use explicit pytest skips; record
actual skipped case count and reason; do not claim acceptance for them.

### Historical research and benchmark gates (not executed)

No provider/live approval given. Lead to use approved named UAT (not active or
original UAT), action-bearing Yahoo example if actually reported, NYSE + Nasdaq,
pinned historical 300 sessions where allowed; retain provider warnings and
refusals. S2 evaluates historical range and S3 explicitly opts in; audit at
least one eligible trade/open position, use labelled test-only close>0 strategy
if none. Compare sampled fills to next expected pinned open, quantities to fixed
hypothetical units, each close equity to cash + units×close, realized/unrealized
P&L and no synthetic action adjustments. Never export raw real data to Git.
For historical S3 timing, run one/three-year ranges on 100/500/1000 synthetic
instruments in lead disposable stack (record exact signal run/revision, actual
sessions and eligible instruments). Measure submission→terminal wall time,
worker peak RSS, PostgreSQL size before/after, row counts and config, repeated
runs with new keys and actual results; compare only like work. No benchmark
seconds or memory result available here. Avoid benchmark changes to root scripts.
Coordinate exact shared identifiers with S4 and Coordinator; Pack B must derive
mode from immutable S3 manifest, never caller override. Existing strict
manifest absence means strict; no mixed-mode comparisons. New mode is not a
change in arithmetic, not verified total returns, not investment advice.
