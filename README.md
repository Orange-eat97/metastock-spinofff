# MetaStock spinoff — local quantitative research stack

This repository contains four independently owned services and the local research
Coordinator. The default local workflow is offline: it uses the trusted built-in
`GOLD` fixture and does not contact a market-data provider.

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

## Run QA

The unified runner keeps each service's committed dependency pins in an isolated
environment. The first run installs them; later runs can omit the switch:

```powershell
./scripts/test-all.ps1 -Scope All -InstallDependencies
./scripts/test-all.ps1 -Scope All
```

`Offline` runs all five independent unit/contract suites and the S3 compatibility
spike. `Database` checks the live S1, S3 and Coordinator integrations plus the
published SQL/permission matrix. `E2E` runs both the numerical S1→S2→S3→S4 golden
pipeline and the Coordinator recovery/pinned batch workflow. `All` runs those
three scopes in order and returns nonzero on any failure.

The destructive S2/S4 fixture suites are opt-in with `-IncludeDisposable` and
require the three dedicated disposable-cluster DSN variables named by the script;
they must never target this integrated volume or another user database. Online
provider smoke tests and performance benchmarks are deliberately outside the
default runner.

Results are written beneath `qa-artifacts/post-fix/unified/`. See
`docs/qa/LOCAL_ACCEPTANCE_REPORT.md` for the tested baseline, exact results, and
remaining acceptance limits.
