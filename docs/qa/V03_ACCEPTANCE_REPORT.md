# Quant Research Engine v0.3 acceptance report

Date: 1 December 2026 (Asia/Singapore)  
Candidate branch: `v03/integration`  
Merged integration input: `18579b333ec9239c1ac56af18f5ad15a646e9a40`  
Preserved implementation/QA checkpoint: `c1e493a1cad8047ca1940f50cf18729add6a55f0`  
Preserved report checkpoint: `01951196e20fc7ac446aaffec289619ca5cc9254`
Latest preserved remote checkpoint before this Yahoo run: `3bdc851`
Merge: not performed

## Decision

The candidate is a **passing integration candidate, but full v0.3
acceptance is withheld**.

The preserved complete local runner passed 299 of 299 executed pytest cases,
with no failures, errors or skips. A subsequent production-import boundary case
and seven opt-in reliability/upgrade nodes also passed, for **307 distinct
passing pytest cases** in the acceptance evidence. The S3 compatibility spike
and Coordinator CLI smoke also passed. This work exercised isolated
dependencies and real PostgreSQL role
boundaries, three disposable destructive-test databases, S1 refresh, correction
and replay, both S2 Explorer versions through TA-Lib, S3 backtesting.py, S4
parity, the expanded five-instrument pipeline, Coordinator recovery and the
complete S2/S4 benchmark matrix.

Live S3 and S4 process-kill recovery, offline-upstream operation, backup/restore,
pending-job survival, a v0.2→v0.3 upgrade on a cloned volume and live Coordinator
partial-branch isolation now pass. The full SQL+publication/Coordinator scale
benchmark also passes. After explicit data-use approval, both online Yahoo
acceptance workflows passed. The MetaStock desktop comparison remains
unexecuted because no comparable licensed baseline was available. That item
prevents a full-acceptance claim. Financial
correctness, causality, corporate-action eligibility and database permissions
were not weakened.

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
| Production source-import boundary | 1 | 0 | 0 | 0 |
| **Core distinct pytest** | **300** | **0** | **0** | **0** |

Seven additional opt-in nodes passed: three S3 live replay/recovery cases, S4
live worker loss, S4 operation with S1–S3 HTTP stopped, live Coordinator partial-
branch isolation, and persisted v0.2 Explorer 1 replay after upgrade. The total
distinct executed pytest inventory is therefore **307 passed, 0 failed, 0
errors, 0 skipped**. Re-executions of six database cases on the upgraded clone
and four core E2E cases are not double-counted.

After adding the boundary case and named opt-in runner surface, every offline
selector was executed again: 282 passed, 0 failed, 0 errors and 0 skipped. The
S3 compatibility spike and Coordinator CLI surface passed in that same run.
Evidence is retained under `qa-artifacts/v0.3/reliability/offline-post-fixed/`.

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
  capability list. After explicit approval, the live acceptance tests below
  exercised the provider without relaxing its identity or action policy.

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
- All three opt-in live nodes passed. A pinned GOLD run replayed identically
  after a real correction while S1 and S2 HTTP were stopped. The exact
  eight-instrument Explorer 2 publication produced the required clean, adjusted,
  unknown-coverage, unsupported-basis, split, dividend, gap and zero-volume
  outcomes.
- A real worker was killed after private staging and before publication. Restart
  marked the job `WORKER_LOST`; public views remained empty, the same key returned
  the terminal failure and a new key succeeded. A separately accepted pending
  job remained `pending` while the worker was stopped and succeeded after restart.

### S4 evaluation

- PostgreSQL integration and numerical parity passed in an isolated disposable
  database.
- The direct accepted golden fixture produced the expected Pack A, B and C
  values. The expanded fixture produced exact Pack A eligibility counts for its
  pass, reject and unavailable paths.
- S4 completed Packs B and C after S1, S2 and S3 HTTP processes were stopped.
  A real evaluation process was killed after 53 private metric rows were staged
  and before its manifest was published; restart produced `WORKER_LOST`, no
  public rows, same-key terminal replay and a successful new-key retry.

### Coordinator

- A live no-op S1 refresh/publish was followed by mixed Explorer 1 and Explorer 2
  batch screening on a shared pinned dataset revision and universe.
- Loss of the S2 screening response was injected. Resume recovered by
  idempotency key without creating a duplicate attempt.
- Persistence, advisory locking, metadata-only permissions and ordinary failure
  recovery passed. The Coordinator has only required metadata access and cannot
  read or mutate service-owned research data.
- A live batch containing one valid Explorer 2 strategy and one nonexistent
  strategy finished `partial`: the valid branch and Pack A succeeded exactly
  once, the invalid branch was isolated as `STRATEGY_NOT_FOUND`, and resume did
  not duplicate successful attempts.

## Reliability, restore and upgrade evidence

- A logical backup of the synthetic reliability database was restored into a
  separate tmpfs PostgreSQL 17 container. Source and restored counts matched:
  head 4, datasets 4, bars 126, signal runs 4, backtest runs 5, evaluation runs
  6 and experiments 0. The dump was 151,307 bytes with SHA-256
  `a0364006d6b5bbd39c8e2d207b2a8dbad66ba81d0ef1f4d5fa001245f3290fe3`.
- The preserved v0.2 volume was mounted read-only and copied to a separately
  named upgrade volume. The original was never started or modified. Current v0.3
  Compose booted the clone, reported every migration already applied and brought
  all services healthy. A physically stored Explorer 1 strategy replayed with an
  exact row-for-row match, and all six live database/permission cases passed on
  the upgraded clone.
- Disposable reliability and upgrade volumes were removed after testing. The
  original v0.3 stack was restarted; the accepted v0.2 and original v0.3 volumes
  remain present.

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

### Full-stack scale benchmark

A separate disposable database was seeded with 1,000 instruments, 756 sessions
and 756,000 deterministic bars. It occupies 228,390,579 bytes before timed
workflows. Two immutable revisions expose 252-session and 756-session coverage;
no provider or normal integrated volume was used.

The live Coordinator → S2 TA-Lib → screening publication → S4 Pack A path was
then timed, including SQL reads, HTTP polling and orchestration. Completed
results are:

| Symbols | Years | Repetitions | Median seconds | p95 seconds |
|---:|---:|---:|---:|---:|
| 100 | 1 | 3 | 1.993 | 2.420 |
| 500 | 1 | 3 | 4.513 | 4.951 |
| 1,000 | 1 | 3 | 8.698 | 10.670 |
| 100 | 3 | 3 | 3.326 | 3.375 |
| 500 | 3 | 3 | 9.238 | 9.316 |
| 1,000 | 3 | 3 | 15.100 | 15.659 |

Every timed workflow published exactly one signal and screening row per
instrument plus nine Pack A metrics. The 18 timed workflows therefore published
9,600 rows in each S2 result set and 162 Pack A metrics. Database size grew from
228,390,579 bytes after the 756,000-bar seed to 241,981,107 bytes after the timed
matrix, a 13,590,528-byte increase. A post-run snapshot observed S2 at 408.9 MiB,
PostgreSQL at 159.5 MiB and S4 at 51.08 MiB; this is current memory, not a peak.

The user-requested checkpoint interrupted one earlier 1,000-symbol attempt after
its signal publication. It was excluded from timings. Coordinator resume reused
that exact signal run, completed screening and Pack A without a new signal job,
and left all 23 disposable experiments complete. Separate failed, partial,
resolved and final logs are retained under
`qa-artifacts/v0.3/scale-full-stack/`.
The completed scale services are stopped. Their narrowly named disposable
volume remains retained because destructive cleanup was not explicitly
authorized; the normal v0.3 stack is healthy on its preserved volume.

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
- Reliability bootstrap: the first run was blocked by the sandbox localhost
  policy (`WinError 10013`) and passed unchanged with approved localhost access.
- Explorer 2 lead fixture: the first entry expression returned `False` rather
  than the required independent `None` on the exit session. The test-only
  strategy was corrected to an explicit undefined division on that session;
  production behavior and the strict oracle were unchanged.
- Worker-kill harness: two preliminary S3 jobs reached private staging but hit
  the configured lock timeout before the slow container poll could kill the
  worker. Direct runtime-role polling made the real kill deterministic. Neither
  preliminary job became public.
- Unified runner: PowerShell initially treated the compatibility spike's
  expected backtesting.py warning on native stderr as a terminating
  `NativeCommandError` after S1 and S2 had passed. The runner now retains native
  stderr while using the process exit code as the result; the complete offline
  rerun then passed.
- Full-stack scale harness: the first seed call used connection-level
  `executemany`, and two matrix preflights assumed tuple rows and attempted a
  coverage read through the deliberately restricted Coordinator role. The seed
  transaction rolled back; result access was corrected and measurement-only
  coverage discovery was moved to the disposable admin channel. The permission
  denial is retained evidence that Coordinator privileges were not widened.
- Yahoo live harness: the first preflight used the wrong local name for the
  Coordinator runtime password and failed before any Yahoo request. The next
  attempt passed the 3-symbol smoke, then correctly rejected `SHOP` because
  Yahoo currently reports exchange `NMS`, not the required `NYQ`. `PATH` was
  independently verified as NYSE/USD/equity/New York with 30 rows and no
  dividend, split or capital-gain event in the test window; the unchanged
  identity and corporate-action gates then passed both workflows.

Failed attempts and the corresponding resolved runs are stored in separate
artifact directories beneath `qa-artifacts/v0.3/`; none was overwritten by the
final green run.

## Online Yahoo acceptance

Explicit data-use approval was supplied on 1 December 2026. The tests used a
fresh Compose project, `metastock-quant-engine-v03-yahoo`, with its own
PostgreSQL volume. yfinance 0.2.66 and TA-Lib wrapper 0.6.8 were observed in the
running images. The Yahoo stack was stopped after evidence capture; its narrowly
named volume was retained, and the normal v0.3 stack was restored healthy.

| Workflow | Result | Actual result |
|---|---|---|
| 3-ticker/30-session smoke | PASS | `BA`, `BRK-B`, `UBER`; 90 accepted bars; revision 1; all three had 30/30 verified XNYS sessions, zero missing sessions, `vendor_reported_unverified` basis and `unknown` action coverage. |
| 12-ticker online screening | PASS | `BA`, `BRK-B`, `CPNG`, `CVNA`, `NET`, `PATH`, `RBLX`, `SNAP`, `SNOW`, `SPOT`, `TWLO`, `UBER`; 360 visible bars at revision 2; nested SMA20/RSI14 Explorer 2 strategy; 12/12 signal rows available; 12/12 screening rows available; 5 passed and 7 rejected; Pack A completed; 36 diagnostic condition rows. |

Both workflows used the live Coordinator. The screening workflow performed an
S1 refresh and publication, S2 registration and actual TA-Lib execution, then
S4 screening evaluation against the pinned revision. Every coverage row retained
`UNKNOWN_ACTION_COVERAGE`, provisional-identity and retrospective warnings.
No provider result was upgraded to verified action data. Separate attempt logs
are retained in `qa-artifacts/v0.3/yahoo-live/`.

## Mandatory gap and explicitly unexecuted test

| Item | Status | Reason/impact |
|---|---|---|
| MetaStock desktop comparison | NOT RUN | No user-provided licensed MetaStock formula, universe, history and timing baseline was available. |

The resolved distinct executed count is therefore 307 passed, 0 failed, 0
errors, 0 skipped. The Yahoo workflows are non-pytest acceptance harnesses and
are recorded separately rather than inflating that count. The row above is
unexecuted and is not disguised as a skip. It must be closed before declaring
full v0.3 acceptance.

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

Externally orchestrated process-kill and upgrade cases are exposed as named
runner nodes after their disposable fixture IDs are prepared, for example:

```powershell
./scripts/test-all.ps1 -Scope OptIn -OptInSuite S3WorkerLoss
./scripts/test-all.ps1 -Scope OptIn -OptInSuite UpgradeReplay
```

The live Yahoo node is additionally guarded by explicit data-use and disposable-
database process variables:

```powershell
$env:V03_YAHOO_DATA_APPROVED='yes'
$env:V03_YAHOO_DISPOSABLE='yes'
./scripts/test-all.ps1 -Scope OptIn -OptInSuite YahooLive
```

The startup uses Compose project `metastock-quant-engine-v03`; the disposable
runner uses three separate tmpfs-backed PostgreSQL 17 clusters and removes them
after the run. The Yahoo node requires a separately named, Yahoo-enabled
disposable stack. No merge, feature expansion, optimization or RAG integration
was performed.
