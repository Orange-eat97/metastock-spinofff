# Coordinator v0.3 — implementation and QA handoff

**Assignment E / coordinator only.** Accepted base: `d7dd6bf23bb2e0b52cfa786c385f683b52eb599d` (`qa/local-integration-completion`). No remote push, no merge. Scope: incremental refresh, shared revision for batch screening, mixed Explorer version support, recovery and failure isolation.

## Source provenance

Direct Git cloning failed (`Could not resolve host: github.com`). The GitHub connector read the exact accepted commit's tree and changed files. The uploaded prior implementation ZIP was used only as a byte source for blobs that matched the accepted commit, with changed files reconstructed from connector reads and verified using `git hash-object`. The complete local coordinator tree hash was `9f43d2892c66b0194e8710f48cdb3edfbc69a092`, exactly matching the coordinator subtree at the accepted SHA. The v0.2 shared and coordinator specification bytes in the project ZIP were verified against the repo's `docs/specifications/` blob hashes `9ac2aef35a8b2fab16cdb38cd3f6bb00ce67ed41` and `7ccb27b381b800aeadfd4d570443e14d1c88178f`. Read v0.3 `00-LEAD-AND-SHARED-CONTRACT.md`, `05-COORDINATOR.md`, and relevant S1 refresh/capability instructions. Inspected the accepted S1/S2 capability endpoints and root runner's DSN wiring. The local Git snapshot contains the exact coordinator subtree only; it is **not** a full clone or a true descendant commit of the integration branch. Deliver the patch against the accepted SHA and apply it in a real worktree.

## Changes and decisions

- Extend existing `validate`, `step`, `pin`, and `workflow` rather than replace the engine. New nested refresh payloads accept provider, explicit tickers, optional dates and mode. Default `mode=refresh` on new submissions; `backfill`/`repair` remain explicit choices (repair requires dates). Existing saved config/envelopes are unchanged. Validate shape/type, date ordering, conflicting import/revision and expected parent before any service call. S1 retains date inference, provider/basis/action logic.
- Capability guard uses S1 `refresh: bool` and `providers: list` (accepted API shape) and S2 `semantics_versions: list`. Checks new submissions after by-key lookup, allowing already accepted jobs to recover even if capabilities change. No AST parsing. Published strategy read accepts both defined versions. If future S1 provider-specific capability shape changes, lead must coordinate additive metadata; this client uses the existing fields and does not guess new fields.
- Preserve ingestion/publication endpoint names, expected parent, strict publication, deterministic attempt keys, same resolved revision/universe and explicit completed session. Add `publication_unchanged` to private JSON manifest. No schema change, migration edit, new SQL query or grant. S1 summaries/warnings kept at step level under existing HTTP 64 KiB limit; no bars or indicators fetched.
- Plan requested dependent steps in existing manifest and mark unsubmitted descendants blocked on failed branch. Existing successful records are untouched. Retry explicit terminal failures only under same payload; known permanent failures (including stale parent and existing provider/data-quality refusals) are not retried. Unknown remote failure codes retain existing explicit-retry behavior; no retry loop. Terminal service codes propagated instead of generic error when available. Old v0.2 fixture path unchanged. Single A/B/C flow retained.
- Existing baseline `test_engine.py` assertions unchanged; its Fake now advertises `explorer-1` as the actual baseline S2 does. This is a stricter test double, not weakened assertions. New tests exercise mixed version and all required recovery paths with deterministic mock behavior. No numeric computation changed. No other service directory, root config, migrations, dependency pins, or contracts changed.

## Executed local QA (actual)

| Test/command | Before | After |
|---|---|---|
| `python -m pytest -q tests/test_engine.py` | 4 passed in 0.07s on exact baseline | 4 assertions included in combined run |
| `python -m pytest -q tests/test_engine.py tests/test_refresh_v03.py` | not applicable | 47 passed in 0.35s (43 added cases, zero skipped) |
| `PYTHONPATH=src python -m coordinator --help` | exit 0 | exit 0 |
| `PYTHONPATH=src python -m coordinator refresh --help` | not separately run | exit 0 |
| `python -m pytest -q tests/integration` | collection error: `ModuleNotFoundError: No module named 'psycopg'` | same collection error, exit 2; no PostgreSQL assertions executed |
| `python -m pip check` in available preinstalled runtime | not run | exit 1: unrelated installed MoviePy requires Pillow <12.0, installed 12.3.0; not a check of isolated target env |
| `git diff --check` | not applicable | exit 0 |

Test environment: Python 3.13.5, HTTPX 0.28.1, pytest 9.0.2; no Python 3.12, psycopg, postgres/psql or Docker executables. Direct Git network DNS unavailable. Isolated Python 3.12 dependency install (`pip install -r requirements.lock`, `pip install -e .`, isolated `pip check`) **not run**. No packages installed globally. No DSN/credentials guessed. No live provider, S1–S4, root E2E, backup/restore or performance run. JUnit for baseline/final unit and failed PostgreSQL collection, environment and CLI logs supplied separately in delivery bundle. The prior lead's 59-case baseline acceptance is historical context, not a result reproduced here.

## Mock evidence / gate E coverage

| Scenario | Observable asserted evidence |
|---|---|
| Refresh R1=7 → R2=8; no-op 7 → 7 | Exactly 1 ingest, 1 publish, 2 signal, 2 screen, 2 Pack A POSTs; eight unique jobs. Persisted envelope exists before each POST; expected parent 7; pinned IDs `[101,102]` before S2. Both signal ranges equal exact as-of. Separate result IDs. Noop flag matches returned revision. |
| Old R1 experiment suspended, new R2 experiment completed | Old resume sends both signal jobs with 7 even after head changes to 8. No automatic latest pin. |
| Lost response after ingest, publish, S2 screen, S2 register | Stored same idempotency key recovered by lookup, all attempt numbers remain 1, batch exactly 8 jobs; standalone register exactly 1. No duplicate POSTs. |
| Independent failure in signal or screen | Descendants blocked with no envelope, other Explorer completes. Ordinary resume sends no new job. Explicit retry increments failed step only, preserves all prior successful step records, no extra refresh/publish, revision stays 8 after head changes to 9. |
| Unsupported capability/provider, stale parent, permanent refusal | No POST if capability unsupported; stale parent stays at 7, no retry or pin; explicit new experiment uses parent 8. Nonretryable failures remain attempt 1. |
| Unknown action warning | Mock `ACTION_COVERAGE_UNKNOWN` and bounded refresh plan summary preserved verbatim. No action eligibility changes. |
| Mixed versions | Existing version IDs pass through; both version manifests accepted; unavailable explorer-2 blocks only its branch. Register AST forwarded unchanged. |
| Legacy compatibility | Trusted GOLD fixture validated unchanged; no refresh capability needed for fixture backfill. Existing single A/B/C uses one signal run; no refresh. |

These are **mock or HTTPX MockTransport** observations, not actual database or remote run IDs. Real manifest/attempt IDs and job counts require lead's live test. Assertions use synthetic UUIDs generated at test time; no actual market rows are represented.

## Reproduce on approved worktree (PowerShell)

From the actual repository, not the local partial snapshot:

```powershell
git fetch origin
git worktree add -b v03/coordinator ../quant-v03-coordinator d7dd6bf23bb2e0b52cfa786c385f683b52eb599d
Set-Location ../quant-v03-coordinator
# Confirm exact SHA and clean status before applying the delivered patch.
git rev-parse HEAD
git status --short
git apply --check /path/to/coordinator-v03.patch
git apply /path/to/coordinator-v03.patch
Set-Location coordinator
py -3.12 -m venv .venv
. ./.venv/Scripts/Activate.ps1
python -m pip install -r requirements.lock
python -m pip install -e .
python -m pip install pytest==9.0.2
python -m pip check
python -m pytest -q tests/test_engine.py tests/test_refresh_v03.py
python -m coordinator --help
```

Use the lead's disposable integrated cluster. Existing root `scripts/test-all.ps1` passes `RESEARCH_TEST_DSN` for coordinator DB tests and `PYTHONPATH=coordinator/src`; use that exact variable and runner-generated coordinator runtime credentials (do not use admin DSN). Runner uses `COORDINATOR_RUNTIME_PASSWORD`, `POSTGRES_DB`, `POSTGRES_PORT` from local config; no credentials are included. With those already exported and installed environment:

```powershell
python -m pytest -q tests/integration
```

Lead runs root `./scripts/test-all.ps1 -Scope Database`, `-Scope E2E`, and `-Scope All` from repository root after S1/S2 integration. Keep new evidence separate from prior QA artifacts.

## Required live scenarios for integration lead (NOT RUN)

1. Using actual S1 fixture/mock provider, publish R1 and register two valid immutable Explorer IDs (one explorer-1, one explorer-2 after S2 gate). Run batch on R1, interrupt after a signal/screen response. Append/correct one bar via S1, run a fresh batch with one nested refresh on R2, inspect both results. Resume R1: old pinned revision and successful IDs unchanged. Repeat no-op refresh in a new submission: S1 returns R2, no additional dataset revision. Verify S1 ingest/publish counts and actual attempt IDs from published job metadata and coordinator history. Keep requested universe and exact completed session fixed. Never contact Yahoo in default tests.
2. Inject lost responses at ingress, publication, registration and screening **after** acceptance through a test transport/proxy or lead runner. Inspect actual `research_private` snapshots as coordinator runtime only; verify same key, request hash, run ID and one accepted job. Record warnings, plan IDs/summaries and results; ensure no raw data in HTTP. No destructive faults on a production database.
3. Inject one Explorer terminal retryable failure (e.g. worker loss) while other succeeds. Verify blocked descendants have no submitted job, explicit retry changes attempt only for failed branch, successful IDs unchanged. Test stale parent rejection and unsupported provider/capability with actual S1; no auto-repin and no retries of permanent errors. Verify unknown-action warnings propagate and S3/S4 eligibility remains strict.
4. Run existing real persistence/least-privilege integration test: owner-only writes, no runtime DDL, no private/bulk reads, concurrent resume lock. Use disposable cluster and existing DSNs. Record actual manifest and attempt IDs, revision and counts, coverage, warnings, process outage/recovery, results before/after and JUnit. Lead owns root tests and migrations. If S1 capability still false or S2 version list lacks explorer-2, gate E is blocked until merged; no fallback.

**Gate E status: partial (offline unit/mock PASS; live/integration BLOCKED).** This is an incremental code candidate, not production readiness. No additional cross-service contract change requested; S1 must implement and accurately advertise refresh, S2 must advertise both versions and retain old-version replay. Lead must verify actual capability shapes and run the integrated acceptance suites. No new migrations or dependency updates required by this patch. Prior unresolved v0.2 design limitations (JSONB snapshots rather than normalized steps; provisional lock; full validation and performance not established) remain outside this narrow increment.
