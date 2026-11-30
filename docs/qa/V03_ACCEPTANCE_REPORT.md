# Quant Research Engine v0.3 acceptance report

Date: 1 December 2026 (Asia/Singapore)  
Candidate branch: `v03/integration`  
Merged integration input: `18579b333ec9239c1ac56af18f5ad15a646e9a40`  
Preserved implementation/QA checkpoint: `c1e493a1cad8047ca1940f50cf18729add6a55f0`  
Remote push/merge: not performed

## Decision

The candidate is a **passing offline integration candidate, but full v0.3
acceptance is withheld**.

The complete local runner passed 299 of 299 executed pytest cases, with no
failures, errors or skips. The S3 compatibility spike and Coordinator CLI smoke
also passed. This run exercised isolated dependencies, real PostgreSQL role
boundaries, three disposable destructive-test databases, S1 refresh, correction
and replay, both S2 Explorer versions through TA-Lib, S3 backtesting.py, S4
parity, the expanded five-instrument pipeline, Coordinator recovery and the
complete S2/S4 benchmark matrix.

Mandatory live process-kill recovery, preserved-volume v0.2→v0.3 upgrade boot,
backup/restore, and the approved online Yahoo smoke were not executed. No data-use
approval was available, so no online market-data request was made. These items
are recorded below and prevent a full-acceptance claim. Financial correctness,
causality, corporate-action eligibility and database permissions were not
weakened.

## Reviewed inputs

The v0.3 shared contract, all five service handoff specifications, the merged
implementation, and the S1, S2, S3, S4 and Coordinator QA reports were reviewed.
Work was performed on `v03/integration`; `main` and the accepted v0.2 baseline
were not modified.

## Host and isolated dependencies

- Windows 10 Home 64-bit, Intel Core i7-13620H, approximately 16.86 GiB RAM.
- Python 3.12.10; Docker client/server 29.9.2; Docker Compose 5.6.0;
  PostgreSQL 17 containers.
- Six isolated environments: `v03-root`, `v03-s1`, `v03-s2`, `v03-s3`,
  `v03-s4`, and `v03-coordinator`. Every `pip check` passed.
- S1: pandas 2.2.3, exchange-calendars 4.13.1, psycopg 3.2.9, optional
  yfinance 0.2.66.
- S2: TA-Lib 0.6.8, NumPy 2.2.6, psycopg 3.2.10.
- S3: backtesting.py 0.6.5, pandas 2.2.3, psycopg 3.2.6.
- S4: NumPy 2.3.5, psycopg 3.2.10.
- Coordinator: HTTPX 0.28.1, psycopg 3.2.9.

Resolved dependency inventories are retained in
`qa-artifacts/v0.3/dependencies/`.

## Accepted v0.2 regression

The accepted v0.2 selectors were rerun in the v0.3 service environments. The 53
independent cases passed (S1 7, S2 13, S3 11, S4 18, Coordinator 4), as did the
S3 compatibility spike. The accepted six live database/E2E cases also passed,
reproducing the 59-case v0.2 result. The independent evidence is in
`qa-artifacts/v0.3/gate-a/resolved/`; the live cases are retained alongside the
v0.3 database/E2E artifacts.

## Final executed result

The final green run used:

```powershell
./scripts/start-local.ps1
./scripts/test-all.ps1 -Scope All -IncludeDisposable `
  -ArtifactRoot qa-artifacts/v0.3/unified-green
```

| Executed suite | Passed | Failed | Errors | Skipped |
|---|---:|---:|---:|---:|
| S1 offline unit/provider | 30 | 0 | 0 | 0 |
| S2 Explorer 1/2 unit and contract | 106 | 0 | 0 | 0 |
| S3 regression/execution/contract | 63 | 0 | 0 | 0 |
| S4 unit/contract/numerical parity | 35 | 0 | 0 | 0 |
| Coordinator orchestration | 47 | 0 | 0 | 0 |
| Integrated database suites | 6 | 0 | 0 | 0 |
| Direct and Coordinator E2E | 4 | 0 | 0 | 0 |
| Disposable S1/S2/S4 PostgreSQL | 8 | 0 | 0 | 0 |
| **Total pytest** | **299** | **0** | **0** | **0** |

The non-pytest S3 backtesting.py compatibility spike and Coordinator CLI smoke
both passed. JUnit and console evidence is in
`qa-artifacts/v0.3/unified-green/`.

## Service acceptance results

### S1 market data

- Incremental refresh, correction publication, no-op publication and historical
  revision replay passed against a dedicated disposable PostgreSQL cluster.
- Concurrent stale-parent publication was rejected.
- The refresh capability was changed to `refresh=true` and
  `refresh_preview=false` only after the acceptance cases passed; an API
  capability assertion protects that state.
- The Docker image supports optional Yahoo installation. The optional image
  built successfully and imported yfinance 0.2.66; the provider appeared in the
  capability list. No online data call was made.

### S2 signal/explorer

- All Explorer 2 functions covered by the v0.3 test inventory executed through
  TA-Lib 0.6.8. Explorer 1 regression compatibility passed.
- The inventory result was 35 implemented, 13 contract-deferred, and two
  optional/not implemented functions, matching the handoff classification.
- Five initial reference-harness failures came from integer `nbdev`, `nbdevup`
  and `nbdevdn` inputs to TA-Lib. The test reference inputs were corrected to
  floats; production behavior and numerical tolerances were unchanged.
- PostgreSQL registration, replay and consumer-role permission cases passed in
  the dedicated S2 cluster.

### S3 backtest

- All unit, contract, backtesting.py regression and ordinary PostgreSQL boundary
  cases passed.
- The expanded fixture verified next-session-open execution and the required
  `MISSING_SESSION`, `ZERO_VOLUME_UNSUPPORTED` and
  `ACTION_COVERAGE_UNKNOWN` rejection reasons.
- Three opt-in live replay/reliability nodes that require externally provisioned
  correction IDs or deliberate worker termination were not executed; see the
  mandatory-gap table.

### S4 evaluation

- PostgreSQL integration and numerical parity passed in an isolated disposable
  database.
- The direct accepted golden fixture produced the expected Pack A, B and C
  values. The expanded fixture produced exact Pack A eligibility counts for its
  pass, reject and unavailable paths.

### Coordinator

- A live no-op S1 refresh/publish was followed by mixed Explorer 1 and Explorer 2
  batch screening on a shared pinned dataset revision and universe.
- Loss of the S2 screening response was injected. Resume recovered by
  idempotency key without creating a duplicate attempt.
- Persistence, advisory locking, metadata-only permissions and ordinary failure
  recovery passed. The Coordinator has only required metadata access and cannot
  read or mutate service-owned research data.

## Expanded fixture and numerical contract

The accepted three-bar `GOLD` fixture remains unchanged. A separate deterministic
fixture adds `V03PASS`, `V03REJECT`, `V03ZERO`, `V03UNKNOWN` and `V03GAP` across
20 XNYS sessions from 1–29 July 2024. `V03GAP` lacks 26 July, `V03ZERO` has zero
volume on 29 July, and action coverage is deliberately known or unknown
independently of price completeness.

Fixture SHA-256:
`10bd0def0f9fd13ea65065ebdc50fb32953e3f3331a2b5246493b07fbf1668ce`.

The real E2E path was S1 ingestion/publication → S2 Explorer 2 nested SMA and
recent-event screening → S3 hypothetical backtest → S4 screening, backtest and
forward-return evaluation. It produced the required passed, rejected and
unavailable screening states and the exact eligibility reasons listed above.

For the accepted `GOLD` case, S2 decisions remained entry
`[true,false,false]`, exit `[false,true,false]`; S3 bought ten at 11 and sold at
13, ending with cash/equity 1020 and realised P&L 20. Pack B remained total return
0.02, total P&L 20, one winning closed trade and zero drawdown. Pack C retained
horizon returns `12/11-1` and `13/11-1`, with both MAEs `10/11-1`.

## Performance results

These are wall-clock measurements on the host above, not cross-machine service
level guarantees. All requested 100/500/1000-symbol, one/three-year points ran.

| Kernel | Symbols | Years | Work | Seconds | Throughput | Peak RSS MiB |
|---|---:|---:|---:|---:|---:|---:|
| S2 simple | 100 | 1 | 25,200 values | 0.016 | 1,625,041/s | 29.99 |
| S2 simple | 100 | 3 | 75,600 values | 0.021 | 3,686,097/s | 30.05 |
| S2 simple | 500 | 1 | 126,000 values | 0.086 | 1,470,595/s | 30.17 |
| S2 simple | 500 | 3 | 378,000 values | 0.105 | 3,604,250/s | 30.18 |
| S2 simple | 1000 | 1 | 252,000 values | 0.179 | 1,405,775/s | 30.15 |
| S2 simple | 1000 | 3 | 756,000 values | 0.201 | 3,762,913/s | 30.23 |
| S2 nested | 100 | 1 | 25,200 values | 0.063 | 402,085/s | 30.24 |
| S2 nested | 100 | 3 | 75,600 values | 0.071 | 1,066,251/s | 30.20 |
| S2 nested | 500 | 1 | 126,000 values | 0.247 | 509,966/s | 30.18 |
| S2 nested | 500 | 3 | 378,000 values | 0.306 | 1,233,427/s | 30.19 |
| S2 nested | 1000 | 1 | 252,000 values | 0.551 | 457,548/s | 30.21 |
| S2 nested | 1000 | 3 | 756,000 values | 0.633 | 1,193,692/s | 30.21 |
| S4 forward | 100 | 1 | 100,800 events | 0.894 | 112,694/s | 29.62 |
| S4 forward | 100 | 3 | 302,400 events | 2.428 | 124,549/s | 33.32 |
| S4 forward | 500 | 1 | 504,000 events | 4.488 | 112,290/s | 29.73 |
| S4 forward | 500 | 3 | 1,512,000 events | 20.927 | 72,251/s | 32.71 |
| S4 forward | 1000 | 1 | 1,008,000 events | 8.565 | 117,692/s | 29.57 |
| S4 forward | 1000 | 3 | 3,024,000 events | 64.912 | 46,586/s | 33.14 |

Raw JSON measurements are in the `benchmark-*.log` files under the final
artifact directory.

## Resolved failures retained for audit

- S2: five TA-Lib reference-input type failures; fixed in the test harness.
- Benchmark harness: POSIX-only `resource` import and Windows memory probe;
  replaced with a portable measurement path.
- S1 disposable bootstrap: TCP was used before PostgreSQL initialization was
  complete; bootstrap now uses the local socket.
- S2 disposable bootstrap: the service test requires database name
  `signal_test`; the isolated cluster now uses that exact name.
- Coordinator smoke: the attempted `coordinator.cli` module path was corrected
  to the package's actual `python -m coordinator` entry point.
- Expanded E2E: accepted execution schema, action-coverage dimension and public
  metric float typing were aligned to the published contracts.
- Existing S1 integration: the test now handles either an absent or already-
  published GOLD parent revision without depending on suite order.

Failed attempts and the corresponding resolved runs are stored in separate
artifact directories beneath `qa-artifacts/v0.3/`; none was overwritten by the
final green run.

## Mandatory gaps and explicitly unexecuted tests

| Item | Status | Reason/impact |
|---|---|---|
| Yahoo 3-ticker/30-session online smoke | NOT RUN | Data-use approval was not supplied; no online market data was requested. |
| Yahoo 10–20 ticker online screening | NOT RUN | Same approval boundary. Optional dependency/image/import only was verified. |
| S3 old-revision replay with S1/S2 HTTP stopped | NOT RUN | Opt-in test needs externally provisioned correction/revision identifiers. |
| S3 worker termination, abandoned-job detection and new-key retry | NOT RUN | Requires deliberate process termination and external setup. |
| Exact S3 opt-in mixed-universe published-data node | NOT RUN | The root expanded E2E covers the product path, but this exact opt-in node was not executed. |
| Live process termination before publication | NOT RUN | No real service process was killed. |
| Orphan-process recovery | NOT RUN | Deterministic recovery tests passed; real orphan recovery was not exercised. |
| Backup and restore | NOT RUN | No destructive restore drill was authorized/executed. |
| v0.2 preserved-volume upgrade boot | NOT RUN | Fresh v0.3 bootstrap passed; the v0.2 volume was intentionally left untouched. |
| Live partial Coordinator branch failure | NOT RUN | Unit failure isolation and live lost-response recovery passed, but live partial-branch injection did not run. |

The final executed count is therefore 299 passed, 0 failed, 0 errors, 0 skipped;
the rows above are unexecuted and are not disguised as skips. They must be
closed before declaring full v0.3 acceptance.

## Reproducible operation

Fresh isolated v0.3 startup:

```powershell
./scripts/start-local.ps1
```

First complete QA run, including dependency installation and destructive tests:

```powershell
./scripts/test-all.ps1 -Scope All -InstallDependencies -IncludeDisposable
```

Repeat run:

```powershell
./scripts/test-all.ps1 -Scope All -IncludeDisposable
```

The startup uses Compose project `metastock-quant-engine-v03`; the disposable
runner uses three separate tmpfs-backed PostgreSQL 17 clusters and removes them
after the run. No push, merge, feature expansion, optimization or RAG integration
was performed.
