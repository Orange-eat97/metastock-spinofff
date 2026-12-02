# Coordinator v0.4 P0 — QA and lead handoff

Status: **offline implementation candidate; live P0 acceptance blocked**.

Baseline: `193b70fa27276ae2d0b72c2a9883bdf13021bb79` (accepted v03/integration checkpoint). Local coordinator tree before edits: `1453c1364ab9c4df7ae884c03a0b662619fe4641`, exact match to the remote Git subtree. Git network DNS was unavailable; the prior delivered source archive was reconstructed and verified against the GitHub connector's tree and the remote baseline. No remote branch, commit, push, merge or work on another service was performed. Local snapshot/patch only; apply to the exact baseline or a lead-approved descendant.

Reviewed: uploaded v0.4 shared and Coordinator handoffs, remote `docs/qa/V03_ACCEPTANCE_REPORT.md`, corresponding v0.2 specifications (coordinator blob `7ccb27b381b800aeadfd4d570443e14d1c88178f`, shared blob `9ac2aef35a8b2fab16cdb38cd3f6bb00ce67ed41`; archive contents verified), v0.3 handoff, actual Coordinator code, tests, baseline producer capability endpoints and published view definitions. The lead's v0.3 evidence (307 distinct cases, live refresh/reliability and benchmarks) is historical evidence, not a v0.4 rerun.

## Scope and decisions

- Optional `refresh.action_policy` is validated, only Yahoo can use `allow_reported`, and explicit values pass to S1. Omitted policy is absent in legacy configs, envelopes and hashes. Explicit Yahoo policy needs `provider_limits.yahoo.action_policies` plus the advertised provider. Other providers may explicitly request `refuse` (legacy refusal); producer DTO acceptance still needs live verification.
- Top-level `research_mode` is explicit opt-in. Explicit `strict` canonicalizes to omission for new configs. Nested mode must match top-level effective policy (omission = strict). A price-series research request must include B/C; no batch B/C. S3 receives `execution.research_mode`, C receives `research_mode`; A and B evaluation do not receive override fields. Unknown/malformed/unsupported requests are rejected, no fallback.
- Existing workflows, IDs, frozen revisions, parent, durable envelopes, request hashes, attempt records, lock and dependencies remain. The new capability checks occur before new POST only, not after a recovered accepted key/run. Stale-parent and reconciliation errors require a corrected new experiment. Existing S1 `ACTION_RECONCILIATION_REQUIRED` is preserved; `*_RECONCILIATION_REQUIRED` treated as nonretryable; lead to confirm distinct changed-history error code used by v0.4 S1. No auto exclusion, basis conversion, action verification, numeric calculation or financial accounting.
- New explicit policy workflows fetch the full producer job summary if the terminal POST envelope is compact. Accepted run ID is persisted before detail fetch. Preserve producer warnings, summary, IDs, capability versions and effective mode in the existing manifest/config/envelope. Available eligibility counts/reasons are producer-owned; `complete` is not equivalent to eligibility. Actual v0.4 producer summary shape and exact semantic labels must be checked live.
- Separate, optional presentation adapter/CLI added, with no role provisioning. Proposed role name `research_presentation`, separate DSN, external export directory, fixed published-view allowlist and bounded reads. `PRESENTATION_V04.md` specifies required grants, safe file paths, limits and live checks. Runtime manifest ownership unchanged. Until lead approves dedicated role, use existing local UAT export process. No superuser/service owner credentials. SQL and permissions are only mock-tested here.
- No changes to financial semantics, public SQL, migrations, existing dependencies or original tests. No new package dependency. Historical Coordinator build/package label retained to avoid unrelated stored-manifest/packaging changes; producer versions remain in step metadata. P1 UI and RAG not started (explicitly gated). No live Yahoo, external RAG or raw-data access.

## Actual QA on current host

Host Python 3.13.5, HTTPX 0.28.1, pytest 9.0.2. Python 3.12, psycopg, Docker and psql absent. No host packages changed. No DSNs or live provider requests used.

| Selector or check | Actual result |
|---|---|
| Exact baseline `tests/test_engine.py tests/test_refresh_v03.py` | 47 passed, 0 failed/skipped; 0.43s |
| After policy implementation, original tests | 47 passed; 0.29s |
| Intermediate v0.4 policy suite + baseline | 88 passed; 0.59s |
| Final baseline + policy + presentation tests | 137 passed; 0.87s, no skips |
| CLI `PYTHONPATH=src python -m coordinator --help` and `export --help` | Passed from source; editable installation not available |
| Both new JSON examples validate | Passed; placeholder IDs only, no producer execution |
| `python -m pytest -q tests/integration` | Collection ERROR (ModuleNotFoundError: psycopg); exit 2, zero DB tests executed |
| `python3.12 -m venv ...` | Failed, command not found (exit 127); required isolated install and isolated pip check not executed |
| Host read-only `python -m pip check` | Failed (exit 1): unrelated MoviePy 2.2.1 requires Pillow <12, host Pillow 12.3.0 |
| Direct Git remote | DNS failure, GitHub read connector used for verification |
| Actual producer/SQL export role integration, root unified tests, strict GOLD arithmetic, clone-volume upgrade and recovery | Not executed in this environment |
| Approved live real-data workflow / repeated refresh / next completed session / benchmarks | Not executed; approval and lead-controlled stack required |
| P1 Streamlit/RAG | Not implemented or tested; gated |

JUnit, console logs, synthetic manifest and mock workflow trace in `qa/v04/`.
Synthetic mock workflow: 8 POSTs, revision 8, complete, about 0.00845s; no actual service computation, database, HTTP network or provider work. This is control-plane-only timing, not a performance benchmark. Generated IDs and producer summary/counts in the synthetic manifest are test doubles, not real research results. No real market data included. Existing 47 assertions are unchanged. The final suite adds 90 cases. The new cases test exact legacy hash oracles captured from the baseline, omitted fields, invalid/conflicting modes, opt-in propagation, historical full-range A/B/C lineage, no-op/changed revision pinning, pre-submission capability refusal, compact terminal summary, lost accepted responses, permanent failures, retry isolation, standalone/reused signals, legacy inflight replay, fixed table exports, lineage/refusal, bounded reads, read-only role configuration (mock), CSV formula-like text safety and unsafe paths.

## Reproduction on lead's isolated stack

From a worktree at exact approved baseline (or lead-approved descendant):

```powershell
git apply --check /path/to/coordinator-v04.patch
git apply /path/to/coordinator-v04.patch
Set-Location coordinator
py -3.12 -m venv .venv
. ./.venv/Scripts/Activate.ps1
python -m pip install -r requirements.lock
python -m pip install -e .
python -m pip install pytest==9.0.2
python -m pip check
python -m pytest -q tests/test_engine.py tests/test_refresh_v03.py tests/test_policy_v04.py tests/test_presentation_v04.py -ra --junitxml=coordinator-v04-unit.xml
python -m coordinator --help
python -m coordinator export --help
# Set RESEARCH_TEST_DSN to the disposable coordinator runtime login supplied by lead.
python -m pytest -q tests/integration -ra --junitxml=coordinator-v04-db.xml
```

Do not use original UAT or accepted volumes. Integration lead owns root test-all/startup and any additional selectors (must include new local test files). No real data or credentials in logs or commits. Lead must verify root/role contracts against the actual combined v0.4 producers.

## Outstanding live acceptance for lead

1. Re-run strict GOLD fixture unchanged with S1–S4: buy 10 at 11, sell 10 at 13, final equity 1020, P&L20, B return .02, C h1=12/11−1 h2=13/11−1. Verify strict omissions preserve producer request hashes and same-key replay for old persisted jobs after upgrade. Re-run v0.3 integrated refresh/recovery replay, role permissions and advisory lock against cloned/fresh disposable stack.
2. New synthetic non-GOLD symbols with same GOLD-shaped bars, unknown action coverage/unverified basis and well-formed action metadata: S1 opt-in accepted; strict S3/C unavailable for eligible event; explicit price-series S3/C arithmetic matches fixture with exact producer mode, basis/source/revision, warnings and reasons. Split-shaped price arithmetic explicitly not shareholder accounting. Missing bar, zero volume, mixed source/basis, stale-parent and changed-price reconciliation remain refused/unavailable. No half-published results or hidden fallback. Confirm new S1 error-code name and advertised provider policy/exchanges, S3 research modes and semantic labels, S4 C modes and B derived policy, S4 refusal of cross-policy comparison. Escalate any divergence, do not change contracts locally.
3. Full historical one-Explorer A/B/C workflow on one pinned revision: one refresh/publication, immutable registered/reused strategy, signals span entire requested history, exact shared signal ID, A exact as_of, B/C explicit mode and producer counts/reasons. Repeat no-op, verify existing old experiments stay pinned after a new publication. Inject lost accepted S3/C response and worker failure; B blocked if S3 fails while A/C can complete; retry only failed branch preserving successful IDs. Test compact terminal response summary and capability downgrade after accepted job. Persist real QA evidence with actual service versions/lock digests and timings.
4. After role approval, run presentation tests against actual dedicated role, verify no widened coordinator-runtime permissions, all selected published table columns and exact lineage, bounded pagination, partial artifacts, NULL and warning exports, credential and file isolation. If role declined use existing UAT export process. Confirm no service-private reads or write privileges. Role provision, startup and root tests are lead-owned.
5. Only after explicit data-use/online approval, use separate UAT stack: bounded sample with actual known supported NYSE/Nasdaq candidates and action-bearing response if available; no assumption provider currently returns action metadata. A/B/C over historical range with `price_series`, verify sample events from exact stored bars; no unavailable/censored events silently zeroed. Same-day no-op and genuinely new session append when available. If Yahoo overlap changes, stop affected refresh and preserve old revision. Record independent price/MetaStock parity and historical performance as pending until measured. No raw provider output committed.
6. Lead's unified v0.4 acceptance, isolated dependency checks and P1 decision remain required. No release or full v0.4 claim. No cross-service or root implementation in this delivery.
