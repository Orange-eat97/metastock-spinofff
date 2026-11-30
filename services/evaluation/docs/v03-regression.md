# S4 v0.3 regression handoff

## Baseline and scope

Accepted upstream commit: `d7dd6bf23bb2e0b52cfa786c385f683b52eb599d` (QA patch). The GitHub API confirmed its root tree `495f045e1b1df5609e5bd5db312acfeecc64c75f` and S4 tree `0ed6c38c121873d21f9d72b6736b95f10104fb1b`. The mounted evaluation source archive was reconstructed locally and `git write-tree` / `git ls-tree` produced the identical S4 tree; all 40 files match. The v0.2 spec archive's S4/shared docs have Git blob hashes `1519bd832cee54ef92a694d5702e6516f531f79e` and `9ac2aef35a8b2fab16cdb38cd3f6bb00ce67ed41`, exactly matching `docs/specifications/` at the accepted commit. Reviewed the v0.3 S4 and shared-contract handoff, and inspected S1/S2 published-view migrations and original GOLD fixture at that commit.

Git transport in this execution environment cannot resolve github.com, so the local repository is a verified S4 subtree reconstruction, not a full Git checkout or a branch with actual upstream ancestry. Deliver a patch relative to that exact subtree, not a commit from an original service branch. No remote writes. Only `services/evaluation/` changes. No runtime code, metrics-1 definitions, SQL/HTTP contract, dependencies, lockfiles or migrations changed. No observed defect in executed cases justified modifying the production engine. The assignment explicitly permits a test-only increment.

## Tests added and oracles

* `tests/unit/test_v03_regression.py`: 17 cases, including GOLD S1 OHLC oracle, application-level Packs A/B/C, exact eligibility reasons, comparisons and denominator/sample count. GOLD: A requested/pass/available=1, coverage/match=1; B 2%, $20 P&L, drawdown=0, win rate=1, profit factor undefined/no_losses; C h1=12/11-1 and h2=13/11-1, MFE respectively 12/11-1 and 13/11-1, both MAE=10/11-1. Separate multi-symbol h2 returns +.2,+.1,-.2, one right-censored; coverage 3/4; event mean 1/30, equal-instrument mean -.025 (not a portfolio), p10=-.14, p90=.18, hit rate 2/3. Loss fixture equity 1000,900,950: return -.05, max drawdown .1, profit factor 0; sample daily volatility and Sharpe use sample standard deviation, RF=0, sqrt(252). July 4 holiday excluded; overlapping events retained. Explicit reasons: corporate_action, unknown_action_coverage, unsupported_price_basis, missing_or_invalid_bar, zero_volume_entry, unknown_calendar, incomplete_calendar, delisted, missing_coverage_boundary; undefined observations retain NULL, status and sample_count. Recording repository tests application behaviour only, not PostgreSQL parity.
* `tests/integration/test_postgres.py`: 3 new cases, original 2 preserved. New cases exercise actual runtime-role SQL, explorer-2 manifests and pinned revision 1 vs 2 with independent replay, comparison policy, SQL/NumPy parity including interpolation and zero observations, staged-event invisibility, plus producer-shaped partial coverage and strict eligibility. `v03_fixture.sql` adds synthetic variants to the original disposable test fixture, with exact revision intervals and no changes to production migrations. The wider fixture has 9 requested, 7 passed, 1 rejected, 1 unavailable, coverage 8/9, match 7/8; seven forward events, one valid, six unavailable with distinct reasons. Revision-1 h1 mean=.1 vs revision-2=.4; replay must preserve old evidence and manifest. Both revisions are prepublished in the fixture, so this is not evidence of live S1 publication.

## Actual QA results (local execution)

| Check | Result |
|---|---|
| Baseline unit + contract, before changes | 18 passed, 0 failed |
| Baseline integration | 1 module skipped (missing psycopg); 2 cases not executed |
| Candidate unit + contract | 35 passed, 0 failed (17 additional cases) |
| Candidate integration | 1 module skipped (missing psycopg); 5 cases not executed |
| `python -m compileall -q src tests` | passed |
| `git diff --check` | passed |
| `python -m pip check` | failed in shared environment: moviepy 2.2.1 requires pillow<12.0,>=9.2.0, installed pillow 12.3.0; unrelated to S4 lock, not isolated-env evidence |
| Python 3.12 separate venv / exact lock installation | blocked: only Python 3.13.5 available, no network, no psycopg |
| PostgreSQL 17 / Docker / actual role and SQL parity | blocked: no server/client/container runtime available |
| Live integrated root E2E, real producer replay after correction, live termination/outage | not run; integration lead gate |

Available environment: Python 3.13.5, NumPy 2.3.5, FastAPI 0.128.2, Pydantic 2.13.5, pytest 9.0.2, HTTPX 0.28.1. Executed tests used these installed packages, not a fresh lock installation. No benchmark claimed. No dependency changes requested; existing `docs/dependencies.md` remains the register. Do not count baseline historical QA as this candidate's execution. SQL fixture and tests are syntax-reviewed/compiled on Python side only; database execution may expose further issues.

## Reproduction on a real checkout (lead)

From clean repo root, fetch the accepted baseline and create a new local worktree (do not use the old service branch):

```bash
git fetch origin
git worktree add -b v03/s4-regression ../quant-v03-s4 d7dd6bf23bb2e0b52cfa786c385f683b52eb599d
cd ../quant-v03-s4
git apply --check /absolute/path/evaluation-v03-regression.patch
git apply /absolute/path/evaluation-v03-regression.patch
cd services/evaluation
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-test.lock
python -m pip check
python -m pytest -q tests/unit tests/contract
# ONLY a separate disposable PostgreSQL 17 cluster. Never the integrated DB.
# Supply EVALUATION_TEST_ADMIN_DSN via a secure environment variable.
python -m pytest -q tests/integration -rs
```

On Windows use `py -3.12 -m venv .venv` and `.venv\Scripts\Activate.ps1`. On the disposable cluster the suite creates/drops roles and schemas and revokes PUBLIC CREATE; it refuses existing app roles/schemas. Run baseline at accepted SHA separately before applying patch if reproducing the full gate. Record stdout/stderr, JUnit, versions and pip check; root QA belongs to lead. When the final candidate is accepted, commit locally; no push/merge without approval.

## Integration lead requests

No cross-service code change required by this increment. S1/S2 must retain current public view columns, pinned revision validity, coverage/action/calendar/basis metadata and immutable strategy/run provenance. S3 retains canonical per-instrument equity/trades and eligibility reasons. Lead should run the original two S4 disposable cases and all three new cases, validate actual producer warnings and explorer-2 runs, replay after a real revision-2 correction, terminate the live worker before publication, check recovery and cross-owner permissions, and execute root expanded E2E. Do not treat Pack A availability as S3/S4 eligibility; do not weaken eligibility rules to obtain numeric results. No full v0.3 acceptance claim until these gates pass.
