# S3 v0.3 regression report — 30 November 2026

**Base:** `Orange-eat97/metastock-spinofff` commit `d7dd6bf23bb2e0b52cfa786c385f683b52eb599d` (`qa/local-integration-completion`). **Scope:** `services/backtest/` only. **Status:** partial local QA; Gate D and live Gate F not accepted. No remote write, merge or branch update.

## Source and approach

Read the v0.3 `00-LEAD-AND-SHARED-CONTRACT.md` and `03-S3-BACKTEST-REGRESSION.md` from the supplied archive. Read v0.2 `docs/specifications/03-backtesting-service.md` at the exact commit, and the byte-identical archived `00-shared-contract.md` (Git blob `9ac2aef35a8b2fab16cdb38cd3f6bb00ce67ed41`; S3 spec blob `63838468e7c7c95b8114783e1614b16a8434f0a3`). Inspected S3 execution, data-quality and input adapter, admission, simulation, persistence and worker code; inspected actual S2 `services/signal/src/signal_service/application/evaluate.py` at that same commit, and root golden E2E. No checkout of the original individual branch was used. Direct Git clone/ls-remote failed (DNS blocked); exact relevant text files fetched via GitHub read connector and reconstructed in a local service-only mirror. Their hashes were checked against the accepted commit tree (`baseline-blobs.txt`). This is not a full checkout and no actual branch/commit with that parent was created. The delivered Git patch is based on the exact original blob of the only changed production file, `e6a22a0ba7d496bd7d2fc257be2a0cd9f6c387fa`.

The assignment is regression-focused, not new trading functionality. First ran original unit suite on byte-identical files before modifying production source (9 passed). Dependency installation was already blocked. Then added 41 published-input contract cases, ran them against the original adapter (33 passed, 8 failed), fixed the demonstrated mismatch, reran original units plus new contract cases (50 passed), and added separate application, library-event and live-stack tests. No test from the baseline was edited. The original library tests were attempted later on the unchanged backend and failed for missing package; they were not reproduced successfully before or after the change.

## Narrow fix and compatibility decision

S2's baseline `evaluate_symbol` emits `data_status='unavailable'` when **entry** is unknown, with `reason='warmup'` or `'undefined_expression'`; a separate exit expression can still be a known Boolean. This is permitted by v0.2 S2 § evaluation and `signals_v1` (entry and exit independently nullable; reason available). The S3 input adapter previously rejected every nonvalid row with either decision non-null, so a legitimate known exit could make an entire instrument unavailable. Eight new tests (two signal semantics versions × two reasons × true/false exit) reproduced this defect before the fix. The adapter now selects the existing `reason` column and accepts this specific producer shape, passing both nullable masks through unchanged. It still rejects a known entry on a nonvalid row, a known exit on a missing-bar row, and a known decision on an unrecognized status/reason. The existing action, price-basis, volume, full session grid, source and revision guards run before signal validation and are untouched. No new reason, SQL view, API field, AST parsing, trading policy, or dependency. Published runs remain immutable; this fix affects only newly computed jobs. Previously failed/unavailable runs are not silently repaired. Unknown entry does not trigger an entry, unknown exit does not trigger an exit, and independent known exit can close an existing position only with the existing `use_exit_signal` policy. `hypothetical-1`, default target, cost restrictions, backend ID and output schemas remain unchanged. No change to backend-native metric handling or warning suppression.

### Eligibility matrix (producer-shaped offline fixtures)

| Case | Expected S3 result | Local reader evidence |
|---|---|---|
| Verified action-free raw, complete grid | eligible | pass |
| Verified action-free vendor split-adjusted | eligible; fictitious units and retrospective warning | pass |
| Same adjusted basis but unknown coverage | ACTION_COVERAGE_UNKNOWN | pass |
| Unknown coverage with complete bars, empty actions; missing/narrow bounds | ACTION_COVERAGE_UNKNOWN | pass |
| Unverified / total-return adjusted / new basis | UNSUPPORTED_PRICE_BASIS | pass |
| Split or dividend at start, middle or end | CORPORATE_ACTION | pass |
| Known actions strictly before/after range, verified coverage | eligible | pass |
| Missing expected session / zero volume | MISSING_SESSION / ZERO_VOLUME_UNSUPPORTED | pass |
| Mixed price basis / source | MIXED_BASIS | pass |
| Missing signal row | SIGNAL_GRID_MISMATCH | pass |
| `explorer-1` and `explorer-2` true/false/null | same masks and pinned lineage | pass |
| Unknown entry + known exit, approved reason | preserve independent masks | pass after fix |
| Invalid nonvalid decision | INVALID_SIGNAL_STATUS | pass |
| Mismatched revision / out-of-range dates / missing pinned dataset | explicit admission failure, no latest fallback | pass |
| Corrected old session, replay old revision | old close 12, new close 11; old input unchanged | pass on fixture only |
| Partial universe / all unavailable / terminal retry | reasons retained; no all-unavailable publication; replay existing key | pass on mocked ports only |

These reader tests assert the real adapter's explicit SQL projections, parameter binding and interval/date predicates against a deterministic row fixture. They do not parse/execute PostgreSQL SQL or establish DB permissions/transaction isolation. Application tests use mocked ports and assert orchestration, not numerical accuracy.

## Test and dependency evidence

Local environment: Python 3.13.5, pytest 9.0.2, Pydantic 2.13.5, pandas 2.2.3; no Python 3.12, Docker, psql, backtesting or psycopg. Offline install `python -m pip install --no-index -r requirements.lock` failed (no backtesting 0.6.5 distribution); `python -m pip install --no-index --no-deps -e .` failed (no pinned setuptools build dependency). Existing environment `pip check` reports an unrelated moviepy/Pillow conflict. Do not treat these installed versions as the release lock. Direct pins unchanged, no new dependency; exact existing backend backtesting.py 0.6.5 remains required (AGPL-3.0, review before commercial integration/distribution; no license claim or code vendoring); pandas, FastAPI, Pydantic, psycopg, Uvicorn, pytest unchanged. Existing lock is direct pins only, not a solved transitive lock; integration lead should preserve accepted environments and record actual pip freeze/check. No dependency installation bypass used for backend tests. No alternate simulator, mocked backend numerical result or skipped test was counted as a pass.

| Command (service dir) | Actual outcome |
|---|---|
| `PYTHONPATH=src python -m pytest -q tests/unit` (baseline) | 9 passed |
| `python -m pytest -q tests/contract/test_v03_published_inputs.py` (before fix) | 33 passed, 8 failed: demonstrated mismatch |
| `python -m pytest -q tests/unit tests/contract/test_v03_published_inputs.py` (after fix, before extra app tests) | 50 passed |
| `PYTHONPATH=src python -m backtest.compatibility` | failed importing missing backtesting |
| `python -m pytest -q tests/contract/test_backend.py` (unchanged baseline backend) | 2 failed, missing backtesting |
| `python -m pytest -q tests/unit tests/contract/test_v03_published_inputs.py` (final) | **53 passed**, 0 failed, 0 skipped |
| `python -m pytest -q tests/unit tests/contract` (final, all cases) | **53 passed, 10 failed**, 0 skipped; all ten fail on missing backtesting (2 baseline + 8 new) |
| `python -m pytest -q tests/integration` (final) | **2 collection errors** (missing psycopg), 0 tests executed; 5 intended cases (1 baseline + 4 new) |
| `python -m compileall -q tests src` | exit 0 on reconstructed source subset |

Logs/JUnit and version evidence accompany the patch in `s3-v03-qa-evidence.zip`. Intermediate results are separate; do not sum passes across reruns. The actual library event oracles, live PostgreSQL tests, Docker build, runtime startup/readiness, worker kill/restart, offline upstream replay, full integrated suite and performance measurement remain BLOCKED. No real-provider data accessed or used. No claim of production readiness or passing v0.3 acceptance.

## Fixture expectations

Do not modify the shared GOLD: 1–3 July 2024; opens 10,11,13; closes 10,12,13; entries T,F,F; exits F,T,F; initial cash 1000, quantity 10, explicit exit on; orders d1 buy / d2 sell; fills d2 10 @11, d3 10 @13; equity 1000,1010,1020; cash 1000,890,1020; closed net P&L 20, holding sessions 1. Extra local library cases: buy 10 @10, close 12 triggers target, next open 11.5 yields +15 cash (+15% trade price return), or next open 9 yields -10; last-bar buy or sell stays unfilled; final mark for open position is unrealised; unknown entry and known exit must not lose the exit; later bar perturbation leaves earlier orders, fills and equity unchanged. Tests assert exact events and UUID5 relationships, not just terminal return. Backend warnings (including open trades at end) are expected to remain visible; no finalize_trades toggle or warning suppression. Library execution not verified in this environment.

For the live mixed `explorer-2` fixture, the integration lead should publish a *separate* deterministic synthetic universe, dates July 1–3 2024, US/USD, same GOLD opens/closes and positive volume for all except noted cases, consistent source and calendar. `clean` raw_verified and `adjusted` vendor_split_adjusted have verified action coverage spanning the interval and no in-range actions; clean can have a verified prior or later action. Both use producer rows entry T,NULL,F and exit F,T,F, second row unavailable with `undefined_expression` (a valid independent exit). Expected both 1020 final, 20 realised and 3 equity rows. Other symbols: `unknown_coverage` complete raw bars but unknown actions; `unverified_basis` vendor_reported_unverified with verified action coverage; `split` or `dividend` known action within interval; `gap` missing middle bar and unavailable S2 row; `zero` middle bar volume zero. All others verified coverage/raw unless specified, and all seven have no published equity/order/fill/trade rows. Expected reasons in matrix. Source and basis consistent between coverage and each bar. No attempt by S3 to create or modify S1/S2 rows. Fixture labels map to actual instrument IDs resolved by the lead; never magic IDs. No S2 AST required inside S3.

## Integration lead: apply and reproduce

From a clean repository, with baseline fetched, use an independent worktree and apply the patch. No remote push without explicit approval.

```sh
git worktree add -b v03/s3-regression ../quant-v03-s3 d7dd6bf23bb2e0b52cfa786c385f683b52eb599d
cd ../quant-v03-s3
git apply --check /absolute/path/s3-v03-regression.patch
git apply /absolute/path/s3-v03-regression.patch
git diff --check
git status --short
cd services/backtest
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-deps -e .
python -m pip check
python -m pip freeze
python -m backtest.compatibility
python -m pytest -q tests/unit tests/contract --junitxml=qa/v0.3/lead-unit-contract.xml
```

On Windows use `py -3.12 -m venv .venv` and `.\.venv\Scripts\Activate.ps1`. Start isolated PostgreSQL 17/Compose with the lead's approved scripts and role setup; set runtime `BACKTEST_DATABASE_URL` securely and `BACKTEST_URL` to the S3 HTTP address. Run S3 API and worker (`uvicorn backtest.api.routes:app --host 127.0.0.1 --port 8003`; `python -m backtest.application.worker`) or the integrated containers. Worker startup runs the existing compatibility spike. Test actual public view reads and role denial; keep DB up throughout.

1. Run root GOLD pipeline unchanged and retain its S3 run ID and original snapshot. Publish a corrected GOLD revision (change July 2 close 12→11 without changing open; keep OHLC valid, same source/basis, verified coverage). Export `BACKTEST_V03_GOLDEN_RUN_ID`, `BACKTEST_V03_CORRECTED_REVISION`. Stop S1/S2 HTTP processes without stopping DB or S3, verify their outage independently, and export `BACKTEST_V03_UPSTREAM_STOPPED=1`. The new live test checks original GOLD, revision membership, new-key replay, same-key idempotence, old manifest/results unchanged, and incompatible revision rejection. The flag is an explicit operator assertion, not automatic outage detection.
2. Provision the separate mixed universe through S1/S2 owners as described. Export `BACKTEST_V03_EXPLORER2_FIXTURE` JSON of shape `{"signal_run_id":"<published UUID>","market_revision":123,"ids":{"clean":1,"adjusted":2,"unknown_coverage":3,"unverified_basis":4,"split":5,"dividend":6,"gap":7,"zero":8}}` with real IDs, not examples. The test consumes actual SQL and S3 API, asserts partial counts/reasons, independent known exit and absent unavailable output.
3. In a disposable stack, use a sufficiently long valid synthetic job and a controlled worker termination **after some private staging commits but before publication**. Lead observes the owner-local staging and public invisibility; kill worker, verify session lock released, restart worker. Export `BACKTEST_V03_ABANDONED_RUN_ID`, `BACKTEST_V03_ABANDONED_KEY`, `BACKTEST_V03_ABANDONED_PAYLOAD` (original payload JSON). The test verifies `WORKER_LOST`, no public rows, same-key terminal failure and new-key successful retry. No production failpoint or destructive operation added. If race-free termination cannot be arranged, record BLOCKED, not PASS.
4. Run `python -m pytest -q tests/integration --junitxml=qa/v0.3/lead-integration.xml`. Missing opt-in fixture IDs skip their cases and are **not** acceptance. Run full root unified suite with lead before merge; run offline outage and permission checks and record fixture hash, actual logs, process observations, and benchmark if available. Do not benchmark/mock substitute library. Measure baseline 100/500 instruments x 1/3 years when approved.
5. Review diff and stage only this service directory. If approval for local commit, `git add services/backtest && git commit -m "S3: regress pinned published inputs and independent exit availability"` from repo root. Do not push or merge without approval.

## Cross-service notes for lead

- Confirm S2 v0.3 preserves `data_status` as entry availability, independently nullable explicit exit, and `reason` vocabulary (`warmup`, `undefined_expression`, `missing_bar`, null for valid). If a new reason is introduced, review compatibility rather than silently relaxing S3 validation. Existing reason column required by v0.2; no migration expected.
- New S1 vendor basis remains fail-closed; no provider may imply verified action-free from empty response. Use verified raw or action-free split-adjusted only, retain retrospective warnings. No cross-service source changes required for this fix.
- Live fixture creation, upstream process outage, controlled worker crash, integrated permissions and root suite belong to integration lead. No root infra/test/QA file edits, migrations, dependency or schema changes in this patch.
