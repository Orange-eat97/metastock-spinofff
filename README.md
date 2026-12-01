# MetaStock spinoff — local quantitative research stack

This repository contains four independently owned services and the local research
Coordinator. The default local workflow is offline: it uses trusted built-in
fixtures and does not contact a market-data provider.

## Start the integrated stack

Prerequisites are Docker Desktop with the Linux engine and Python 3.12. From the
repository root, run one command:

```powershell
./scripts/start-local.ps1
```

The script creates an ignored `.env` with local disposable-development passwords
when needed, builds the images, applies migrations in S1 → S2 → S3 → S4 →
Coordinator order, starts the required S3 worker, and waits for readiness. APIs
bind only to localhost on ports 8001–8004; PostgreSQL binds to 55432. Stop the
containers without deleting their volume with `./scripts/stop-local.ps1`.

The default Compose project is `metastock-quant-engine-v03`, so the accepted
v0.2 volume is not modified. To install the optional Yahoo provider in the S1
image, use `./scripts/start-local.ps1 -EnableYahoo`. That switch installs the
provider only; do not request online data without the applicable data-use
approval.

## Run QA

The unified runner keeps each service's committed dependency pins in an isolated
environment. The first run installs them; later runs can omit the switch:

```powershell
./scripts/test-all.ps1 -Scope All -InstallDependencies -IncludeDisposable
./scripts/test-all.ps1 -Scope All -IncludeDisposable
```

`Offline` runs all five independent unit/contract suites, the S3 compatibility
spike and the production cross-service import boundary. `Database` checks the
live S1, S3 and Coordinator integrations plus the published SQL/permission
matrix. `E2E` runs the accepted and expanded numerical
S1→S2→S3→S4 pipelines plus the Coordinator refresh, recovery and pinned mixed-
Explorer batch workflows. `Benchmark` runs the S2 expression and S4 forward-
return matrices at 100/500/1000 symbols over one and three years. `All` runs all
four scopes in order and returns nonzero on any failure.

Process-kill, upstream-outage and upgrade-volume checks are deliberately named
opt-in suites because an integration lead must first prepare a disposable stack
and export the fixture IDs produced by `scripts/qa/`. For example:

```powershell
./scripts/test-all.ps1 -Scope OptIn -OptInSuite S3WorkerLoss
./scripts/test-all.ps1 -Scope OptIn -OptInSuite CoordinatorPartial
```

Available names are `S3Replay`, `S3WorkerLoss`, `S3Explorer2`, `S4WorkerLoss`,
`Outage`, `CoordinatorPartial`, `UpgradeReplay`, `ScaleFullStack` and
`YahooLive`. The scale
node requires a fresh disposable stack seeded by
`scripts/qa/benchmark-full-stack.py seed` and the explicit
`V03_SCALE_DISPOSABLE` guard. The runner refuses to start an opt-in node when its
externally prepared identifiers are absent, rather than silently skipping it or
pointing it at the normal integrated volume.

`YahooLive` performs real online market-data requests and writes two workflows
to the current database. Stop the normal stack without deleting its volume, then
start a fresh stack with a separate project name:

```powershell
./scripts/start-local.ps1 -ProjectName metastock-quant-engine-v03-yahoo -EnableYahoo
```

Then set both `V03_YAHOO_DATA_APPROVED` and `V03_YAHOO_DISPOSABLE` in the
process environment before selecting the node.
The two affirmative guards make data-use approval and the operator's disposable-
database attestation explicit.

The destructive S1/S2/S4 suites are opt-in with `-IncludeDisposable`. The runner
creates three isolated PostgreSQL clusters on ports 55433–55435 with random
credentials and removes their tmpfs-backed data when it finishes. They never
target the integrated stack or a user database. Use `-KeepDisposable` only while
diagnosing a test failure.

Results are written beneath `qa-artifacts/v0.3/unified/`; use `-ArtifactRoot` to
retain named runs separately. See `docs/qa/V03_ACCEPTANCE_REPORT.md` for the
executed v0.3 results, benchmark measurements and outstanding mandatory gates.
The accepted v0.2 evidence remains documented in
`docs/qa/LOCAL_ACCEPTANCE_REPORT.md`.
