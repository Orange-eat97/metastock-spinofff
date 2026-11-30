# Local acceptance report

Date: 30 November 2026 (Asia/Singapore)  
Candidate branch: `qa/local-integration-completion`  
Baseline and `origin/main` at execution: `cf4b105c6f97be9f1464376a3cc19d4601b74520`  
Remote push/merge: not performed

## Decision

The requested local minimal integration is **PASS**. A clean PostgreSQL volume can
be bootstrapped with one command, all four services and the S3 worker become
ready, the existing independent and database suites pass, the trusted `GOLD`
pipeline produces the required values, and the Coordinator repeats it with a
pinned revision, two-strategy batch screening, and lost-response recovery.

This is not a blanket v0.2 production acceptance. The expanded shared fixture,
full outage/restore matrix, incremental provider refresh, online provider smoke,
and performance/MetaStock comparison remain explicitly unexecuted or blocked as
listed below. No financial or data-quality rule was relaxed.

## Environment

- Windows host, PowerShell, Python 3.12.10.
- Docker Engine 29.9.2, Docker Compose 5.6.0, PostgreSQL 17 container.
- Localhost bindings: PostgreSQL 55432; S1–S4 APIs 8001–8004.
- Isolated Compose project/volume:
  `metastock-quant-engine` / `metastock-quant-engine_quant_engine_pgdata`.
- Runtime roles are LOGIN, non-superuser roles. Owner roles are NOLOGIN.
- Resolved core packages: S1 exchange-calendars 4.13.1, pandas 3.1.1,
  psycopg 3.2.9; S2 TA-Lib 0.6.8, NumPy 2.2.6, psycopg 3.2.10;
  S3 backtesting.py 0.6.5, pandas 2.2.3, psycopg 3.2.6; S4 NumPy
  2.3.5, psycopg 3.2.10; Coordinator HTTPX 0.28.1, psycopg 3.2.9.

Service dependencies were installed in separate ignored `.qa-venvs` folders.
All `pip check` invocations passed. The service requirement files remain
candidate/direct locks where their own comments say so; resolved transitive
versions are therefore evidence for this host, not a cross-platform lock claim.

## Baseline retained

| Suite | Passed | Failed | Skipped | Evidence |
|---|---:|---:|---:|---|
| S1 unit | 7 | 0 | 0 | `qa-artifacts/s1/` |
| S2 unit/contract | 13 | 0 | 0 | `qa-artifacts/s2/` |
| S3 unit/contract | 11 | 0 | 0 | `qa-artifacts/s3/` |
| S4 unit/contract | 18 | 0 | 0 | `qa-artifacts/s4/` |
| Coordinator unit | 4 | 0 | 0 | `qa-artifacts/coordinator/` |
| S2 disposable PostgreSQL | 0 | 1 | 0 | `qa-artifacts/s2-integration/` |
| S4 disposable PostgreSQL | 2 | 0 | 0 | `qa-artifacts/s4-integration/` |

The independent baseline was 53 passed. The S3 compatibility command also
passed. The single S2 failure was PostgreSQL
`ObjectNotInPrerequisiteState` from deleting a multi-table public view where the
test expected only `InsufficientPrivilege`.

## Corrections and infrastructure

### S2 exception expectation

The final S2 test separately proves:

- `evaluation_runtime` has no DELETE privilege on
  `signal_read.signals_v1` or `signal_private.signal_rows`;
- direct deletion of the underlying private relation is rejected with
  `InsufficientPrivilege`; and
- deletion from the non-updatable multi-table view may be rejected with either
  `InsufficientPrivilege` or `ObjectNotInPrerequisiteState` because PostgreSQL
  can check view updatability first.

The security assertion is stronger than the baseline and the resolved disposable
suite passed 1/1. The first post-edit attempt incorrectly asked the consumer to
resolve the private schema and failed; that evidence is retained separately from
the resolved run in `qa-artifacts/post-fix/s2-integration/` and
`qa-artifacts/post-fix/s2-integration-resolved/`.

### Shared runtime

- Added root Compose, generated ignored environment configuration, PostgreSQL
  role bootstrap, ordered one-shot owner migrations, API health checks, and the
  separate S3 worker process.
- Standardized `coordinator_runtime`; removed the unresolved
  `research_runtime` grant.
- Coordinator receives S1 dataset/instrument/session metadata and existing
  service run-manifest metadata only. It cannot read S1 OHLCV/coverage, S2
  signals, S3 equity, S4 metrics, or any service-private tables; it has no DELETE
  or DDL privilege.
- Coordinator persistence is limited to SELECT/INSERT/UPDATE on experiments,
  SELECT/INSERT on append-only attempt events, and sequence usage.
- Replaced the incompatible CSV import path with S1's strictly validated built-in
  fixture ingestion contract. Arbitrary CSV cannot claim trusted coverage.

A verified empty-volume start applied migrations in the exact order S1 → S2 →
S3 → S4 → Coordinator and reached all four readiness endpoints. Re-running the
migrator reported every migration already applied. Evidence is in
`qa-artifacts/post-fix/fresh-bootstrap/`.

## Final executed results

The exercised command was:

```powershell
./scripts/start-local.ps1
./scripts/test-all.ps1 -Scope All
```

The final unified run produced 59 passed, 0 failed, 0 errors, and 0 skipped:

| Final unified scope | Passed | Failed/errors | Skipped |
|---|---:|---:|---:|
| Five offline unit/contract suites | 53 | 0 | 0 |
| S1 live API/PostgreSQL | 1 | 0 | 0 |
| S3 existing PostgreSQL integration | 1 | 0 | 0 |
| Coordinator persistence/lock/permissions | 1 | 0 | 0 |
| Published SQL columns/role matrix | 1 | 0 | 0 |
| Direct golden pipeline | 1 | 0 | 0 |
| Coordinator research/recovery/batch | 1 | 0 | 0 |

The final console log and individual JUnit files are in
`qa-artifacts/post-fix/unified/`. Including the independently executed resolved
S2 case and retained S4 disposable cases, the acceptance evidence contains 62
distinct passing pytest cases. S4 was not rerun after the infrastructure-only
changes; its two baseline cases remain the actual disposable-cluster evidence.

Two harness problems were observed and resolved without changing product
semantics: an S3 collection error when using the dependency-minimal root harness
(`qa-artifacts/post-fix/s3-integration/collection-error.xml`), and missing
`PYTHONPATH` for the runner's standalone S3 compatibility command. The resolved
S3 case and final runner both pass.

The Coordinator container image also built successfully, `pip check` passed, and
the actual CLI command `import-fixture --name golden-v1` completed at revision 1
with three accepted bars and a duplicate publication reporting zero changed bars.

## Golden numerical evidence

The live services published three `GOLD` rows for 1–3 July 2024. S2 produced
entry decisions `[true, false, false]`, exit decisions `[false, true, false]`,
and one passed screen on 1 July.

S3 used next-session-open execution: buy 10 units at 11 on 2 July, then sell at
13 on 3 July because of the explicit exit. The published equity path was:

| Session | Cash | Quantity | Equity |
|---|---:|---:|---:|
| 2024-07-01 | 1000 | 0 | 1000 |
| 2024-07-02 | 890 | 10 | 1010 |
| 2024-07-03 | 1020 | 0 | 1020 |

Final realised P&L was 20, final/unrealised P&L was 0, final quantity was 0,
and one trade closed. Pack A returned requested=1, passed=1, coverage=1,
match_rate=1. Pack B returned total_return=.02, total_pnl=20,
closed_trade_count=1, max_drawdown=0, win_rate=1, open_position_count=0, and
profit_factor undefined with reason `no_losses`.

Pack C used the next open (11) as its event entry. Horizon 1 return and MFE were
`12/11 - 1` (approximately 0.09090909), horizon 2 return and MFE were
`13/11 - 1` (approximately 0.18181818), and both MAEs were `10/11 - 1`
(approximately -0.09090909). Each horizon had one event.

The live Coordinator recovery test accepted a real POST and then simulated loss
of the response before its run ID was saved. Resume recovered by idempotency key
without a second attempt, completed Packs A/B/C on the pinned revision, and a
second resume performed no work. Batch screening used two distinct Explorer
versions on that same revision and produced distinct signal and screening run
IDs for both.

## Acceptance matrix and unexecuted work

| Gate | Status | Notes |
|---|---|---|
| G1 source/build | PASS | Five isolated environments and all service/Coordinator images built; no import failures. |
| G2 existing tests | PASS | 53/53; TA-Lib 0.6.8 and backtesting.py 0.6.5 compatibility passed. |
| G3 database | PASS | S2 1/1, S3 1/1, S4 2/2 retained; new S1, Coordinator and SQL contract cases pass. |
| G4 integrated smoke | PASS | Actual S1→S2→S3→S4 and Coordinator numerical smoke passed. |
| G5 reliability | BLOCKED | Replay, permissions, advisory locking and lost-response resume passed. Live process-kill/outage independence, revision-2 correction replay, backup/restore and abandoned-worker recovery were not executed. |
| G6 screening batch | BLOCKED | Two real Explorers on one pinned revision passed. Live partial-branch failure injection, later-revision submission, and end-to-end incremental refresh were not executed; S1 still advertises `refresh=false`. |
| G7 provider/performance | NOT RUN | Online Yahoo smoke, 100/500/1000-symbol performance runs, and MetaStock comparison require separate scope/data and were not requested for this offline correction. |

The expanded lead-owned E2 golden fixture (three-symbol pass/reject/unavailable,
corporate actions, corrections, right-censoring, missing sessions, target gap and
invalid batches) was not implemented or executed. Existing unit/disposable tests
cover several of those semantics, but they are not represented as a single live
integrated fixture. These unexecuted items prevent claiming the entire original
v0.2 milestone accepted; they do not invalidate the completed minimal offline
workflow requested here.

No online market request, feature expansion, optimization, RAG work, push, or
merge was performed.
