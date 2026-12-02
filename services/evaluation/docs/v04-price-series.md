# S4 v0.4 — price-series implementation and QA handoff

## Baseline, scope and delivery

Read the supplied `00-INTEGRATION-README(5).md`, `04-S4-EVALUATION.md`, v0.2 and v0.3 evaluation specifications, and baseline `docs/qa/V03_ACCEPTANCE_REPORT.md`. Required baseline: `193b70fa27276ae2d0b72c2a9883bdf13021bb79`. Its remote root tree is `933d6e69ecdfd18d4085f8ad99a95884ae88fcd7`; the local reconstructed `services/evaluation/` tree verified exactly as `d251c79c5f452e40784a97da6a6cb5d20b868f84` before changes. Direct git clone/ls-remote cannot resolve github.com here. The local `v04/s4-evaluation` branch is therefore a verified subtree reconstruction, not an upstream-ancestry checkout. Deliver a diff against the exact subtree; do not push that synthetic history. No remote changes authorized or performed. Implementation only within `services/evaluation/`. No new dependencies, SQL migration, grants, output view columns or upstream imports. `metrics-1` retained; implementation version 0.4.0.

## Implementation

- Forward payload optional `research_mode`: omission/explicit `strict` canonicalize to the original exact dictionary and hash; `price_series` retained and distinct. Same-key terminal replay still uses existing repository path before new admission. New opt-in config stores per-symbol pinned `market_inputs` and explicit mode. Old strict config shape retained and strict mode inferred from omission. No recomputation of saved jobs. The existing strict check ordering and reason strings remain. Price-series only bypasses action coverage/action-window checks and allows the two additional recognized price bases. Existing source columns are read and validated on each expected price window; nonfinite/invalid OHLCV and mixed basis/source remain unavailable, no silent correction. Same expected-session and right-censoring semantics, unchanged formulas and NumPy reductions. No adjusted-price conversion, portfolio, recall or significance metric.
- Pack B derives policy from the S3 manifest, requires matching semantics, evaluates canonical equity/trades and preserves native metric provenance. Missing or inconsistent manifests fail closed; strict absence of the mode within a valid manifest is accepted. Neither caller override nor S3 computation is added. Pack A production logic unchanged; tests exercise diagnostics present/absent.
- Price-series runs and per-metric provenance identify mode, source/basis (universe metrics reference run config), revision, manifest hash, implementation versions, warnings and hypothetical nature. Keep upstream warning codes and prioritize required policy warnings under bounded response cap. A generic retrospective source flag is retained as such; `RETROSPECTIVE_ADJUSTMENT` is additionally used for declared adjusted bases (or carried from producer), not inferred for all unverified raw data. Known actions are flagged, not accounted for. Pack C includes opt-in-only `mean_instrument_return` (equal weight over instrument means with at least one valid event); `mean` continues to weight events. Strict result rows/counts unchanged; this additional row uses the existing metric schema. No new SQL fields.
- Comparison validates pack and version and forbids different B/C modes regardless of override. Explicit strict equals legacy absent in S3 execution config comparisons. Existing declared single changed dimension retained for same-mode results. Price-series comparison summary repeats hypothetical warning codes and retains underlying immutable lineage. Source and coverage are obtained only through S1 public views, and the current S3 `execution_config`/`execution_semantics` contract is used directly.
- Synthetic SQL fixture updated to expose the already-published S1 `source` columns and the actual S3 legacy semantics `hypothetical-1` rather than an old test-only `execution-1` placeholder. Existing test assertions unchanged. Existing Pack B unit test doubles now contain valid producer-shaped manifest metadata instead of allowing an artificial missing-manifest fallback. Separate v0.4 symbols and revised price rows preserve all GOLD/v0.3 fixture values.

## Local numerical oracles and acceptance evidence

| Case | Oracle |
|---|---|
| Original GOLD | A requested/pass=1; B return .02, P&L20, drawdown 0, profit factor NULL/no_losses; C h1=12/11-1, h2=13/11-1, both MAE=10/11-1 |
| Same series unverified/known action | strict C unavailable, opt-in h1/h2 unchanged; exact warnings |
| Split-shaped 100→50 | h2 return -.5, MFE .05, MAE -.51, not split accounting |
| Event returns +.2,+.1,-.2; 1 censored | n_valid=3, n_event=4, coverage=.75, mean=1/30, hit_rate=2/3, p10=-.14, p90=.18; equal-instrument mean=-.025 (2 instruments) |
| Mixed source/basis, invalid or missing expected bar | missing_or_invalid_bar; zero-volume entry -> zero_volume_entry; arbitrary basis -> unsupported_price_basis |
| Calendar/delisting/boundary | exact old reasons and censoring; unknown signals counted independently |
| 25-session synthetic audit | independent Python slice oracle for h1/h5/h10/h20, fixed-revision prefix equality; censored labels NULL |
| Pack B relaxed synthetic producer | total return .02, no_losses, unavailable rows NULL, retained native provenance; S3 mode/semantics mismatches rejected |
| Pack A diagnostic on/off | disabled: nine rows, condition_diagnostics not_available/missing_input; enabled: actual condition pass rate and unknown counts |

New DB tests cover API strict/opt-in idempotency, mode mismatch, SQL vs NumPy parity, publication of per-event evidence, prior revision replay, corrected revision, Pack A diagnostics and Pack B producer-shaped manifests. Existing DB tests cover worker-loss recovery and staging invisibility. The revision fixture is prepublished, not evidence of live S1 refresh. These tests have **not** been executed here. A live historical approved-data run is mandatory for integrated acceptance. No raw market data or provider response in these changes.

## Actual QA, this execution environment

| Check | Result |
|---|---|
| Before changes unit/contract | 35 passed, 0 failed |
| First policy increment | 81 passed, 0 failed |
| Final unit/contract | 86 passed, 0 failed (51 additional cases) |
| Python compileall | passed |
| Git diff --check and clean application | passed (see QA evidence) |
| Baseline DB tests | 1 skipped module, 5 cases unexecuted |
| Candidate DB tests | 1 skipped module, 7 cases unexecuted; pytest exit 5, missing psycopg |
| Offline lock install dry-run | failed (missing psycopg wheel) |
| Shared pip check | failed: unrelated moviepy 2.2.1 requires pillow<12.0,>=9.2.0; installed 12.3.0 |
| Required isolated Python 3.12 env / PG17 / Docker | not run (unavailable) |
| Live worker kill, stopped upstream, clone upgrade, integrated E2E, approved real historical UAT | not run |

Synthetic CPU-only kernel smoke, 100 symbols × 252 decision sessions × four horizons = 100,800 events per run, same machine, one repetition (not SLA): baseline .656s / 95.64 MiB peak RSS; candidate strict .715s / 95.14 MiB; candidate price-series .684s / 95.15 MiB. Candidate adds source and volume validation; fixture source metadata is explicit. No DB/HTTP/persistence time or growth measured; full scale and live historical S3/C measurements are pending lead-controlled environment. Raw JSON, console logs, and JUnit reports in separate QA archive. All timing values are observed, not promised throughput.

## Reproduce

From a real repo checkout:

```bash
git fetch origin
git worktree add -b v04/s4-evaluation ../quant-v04-s4 193b70fa27276ae2d0b72c2a9883bdf13021bb79
cd ../quant-v04-s4
git apply --check /path/to/evaluation-v04.patch
git apply /path/to/evaluation-v04.patch
cd services/evaluation
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-test.lock
python -m pip check
export PYTHONPATH=src
python -m pytest -q tests/unit tests/contract
python -m compileall -q src tests
python tests/benchmarks/forward_kernel.py --symbols 100 --years 1 --mode strict
python tests/benchmarks/forward_kernel.py --symbols 100 --years 1 --mode price_series
```

On Windows use `.venv\Scripts\Activate.ps1` and `$env:PYTHONPATH='src'`. Set `EVALUATION_TEST_ADMIN_DSN` only to a **fresh disposable PG17 cluster**, not an app/UAT database: fixtures create/drop schemas and roles and revoke public privileges. Run `python -m pytest -q tests/integration -rs`. Lead owns root runner, real worker-loss tests, old job upgrade/replay and any named live UAT stack. Do not stop a running UAT or use production volumes. No online price-series acceptance without explicit approval and usage rights.

## Read-only result selection examples (parameterized SQL, authorized consumer role)

The UI/consumer must use lead-approved read-only view grants; do not add any grants here or give Coordinator bulk result access. First read the run manifest and warnings; absence of research_mode for legacy B/C means strict. In the examples `:run_id`, `:scope`, `:horizon`, `:instrument_id` are bound parameters, not string substitutions.

```sql
SELECT evaluation_run_id, pack, market_revision, metric_set_version,
       config, warnings, summary, implementation_version
FROM evaluation_read.runs_v1 WHERE evaluation_run_id = :run_id;

SELECT scope_key, metric_name, horizon_sessions, value, unit,
       sample_count, status, reason, provenance
FROM evaluation_read.metrics_v1
WHERE evaluation_run_id = :run_id AND scope_key = :scope
  AND horizon_sessions = :horizon
ORDER BY metric_name;

SELECT instrument_id, signal_session, horizon_sessions, entry_session,
       endpoint_session, entry_price, endpoint_price, return_fraction,
       mfe_fraction, mae_fraction, status, reason
FROM evaluation_read.forward_events_v1
WHERE evaluation_run_id = :run_id AND instrument_id = :instrument_id
  AND horizon_sessions = :horizon
ORDER BY signal_session;
```

For live numerical audit, join the event's exact entry/endpoint and expected interval to `market_read.daily_ohlcv_v1` with the run's pinned revision (`valid_from_rev <= :revision AND (valid_to_rev IS NULL OR :revision < valid_to_rev)`); independently calculate `close / open - 1`, `max(high)/open - 1`, `min(low)/open - 1` for several valid h1/h5/h10/h20 events, compare count/mean/hit-rate and retain censored rows. Never substitute latest data or use unapproved raw exports. Do not label results verified investor total returns.

## Integration decisions and blockers

No required SQL contract migration. Lead needs to freeze and confirm the supplied field names, confirm S1 `source`/coverage warnings and S3 mode/semantics are actually published, propagate Coordinator optional request mode only to the specified fields, and approve any UI reader access separately. Strict source checking uses coverage.source as the expected source; mixed source windows deliberately remain unavailable. Old terminal artifacts are untouched, strict canonical request and replay logic preserved; live upgrade evidence still required. The explicit new equal-instrument metric uses existing generic metric rows only, opt-in runs only, to preserve strict row-count contract. No benchmark-relative return or frontend logic added. Review and run all mandatory dependency, PostgreSQL and live acceptance tests before claiming full v0.4 acceptance.
