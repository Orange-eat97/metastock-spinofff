# Quant research coordinator — v0.3 incremental candidate

Local CLI, not a fifth HTTP service. Retains the v0.2 job envelope and orchestration for import-fixture, refresh, register, screen, batch-screen, backtest, forward, research, inspect and resume. No computation or provider SDKs.

## Setup

Python 3.12+ in a separate environment. `pip install -e .` then `python -m coordinator --help`. Apply `migrations/001_research.sql` as the research owner; infra must grant the runtime privileges listed in the migration and SELECT on the explicitly referenced published metadata views (dataset, instrument identity, sessions, strategy versions and signal-run manifests). Set `RESEARCH_DSN` to the non-owner runtime DSN. Configure `MARKET_URL`, `SIGNAL_URL`, `BACKTEST_URL`, `EVALUATION_URL` (default localhost ports 8001–8004; provisional). No bulk views required. Root Compose/roles belong to infra. Do not run as superuser.

## Usage

From coordinator directory, after installing and starting dependencies:

```
python -m coordinator import-fixture --name golden-v1
python -m coordinator register --strategy explorer.json
python -m coordinator batch-screen --config batch.json
python -m coordinator inspect --experiment UUID_FROM_OUTPUT
python -m coordinator resume --experiment UUID_FROM_OUTPUT
python -m coordinator resume --experiment UUID_FROM_OUTPUT --retry-failed
```

The `golden-v1` import uses S1's trusted built-in `fixture` provider for `GOLD`
from 2024-07-01 through 2024-07-03. Override its configuration via
`GOLDEN_FIXTURE_CONFIG` only with the same validated provider, ticker and date
contract; arbitrary CSV cannot self-certify its action coverage. Use actual
strategy version UUIDs from registration and instrument IDs from S1 or explicit
tickers. See examples/batch.json for the shape. For a later run of an otherwise
identical config, provide a new `submission_id` UUID; identical normalized config
deduplicates to the same experiment. Use `--deadline` before the subcommand. Exit
0 success (or successful inspect), 2 invalid CLI/config, 3 failed/partial, 4
uncertain/transient. JSON stdout; safe diagnostic stderr.

Modes: `refresh` accepts nested `refresh` (S1 ingestion payload), optional expected parent. New submissions default the nested `mode` to `refresh`; explicitly request `backfill` or `repair` to retain those ingestion modes. Saved pre-v0.3 configurations and already submitted payloads are not rewritten. `screen` accepts a version ID, as_of, explicit universe and revision/head_at_submission. `batch-screen` accepts distinct existing version IDs (max 50); optional one refresh. `backtest` accepts one signal_run_id and ordered dates, execution, optional evaluate_backtest. `forward` accepts one signal_run_id, dates and horizons. `research` accepts strategy/strategy_version_id or signal_run_id, dates, selected packs A/B/C and as_of for A. S2 AST and S3 execution domain validation remain service-owned.

## Recovery and implementation decisions

Durable JSONB experiment snapshots and append-only transition snapshots are used instead of a normalized experiment_steps table. A session advisory lock serializes resume. Each POST envelope is persisted before sending; by-key recovery and polling reuse the same request and key. Terminal failure requires explicit --retry-failed. Batch uses the same frozen revision; a completed experiment is not recomputed. Independent branches continue after terminal failures. Uncertain transport returns resumable pending; rerun resume. Direct SQL reads restricted to metadata views. No root infrastructure or other service code modified.

## Incremental refresh and mixed-version screening (v0.3)

The following examples are opt-in real-provider requests, not the offline default
or permission to acquire data. Run only after the integration lead enables a
supported provider and reviews data rights. The example UUIDs are placeholders;
replace both with real immutable Explorer version IDs returned by `register`.
Choose an actual completed session for `as_of`. S1 owns calendar resolution,
requested/default ranges, provider retries, data basis, and action coverage.

```sh
python -m coordinator --deadline 300 refresh --config examples/refresh.json
python -m coordinator --deadline 300 batch-screen --config examples/refresh-batch.json
```

Use **one** of these workflows if the batch is intended to refresh once: the
batch config already includes ingestion/publication, so a preceding standalone
refresh is unnecessary. The coordinator checks advertised S1 `refresh` and
`providers` before a new refresh POST, and S2 `semantics_versions` before a new
strategy/signals POST. It accepts `explorer-1` and `explorer-2` in published
strategy manifests, forwards the original strategy payload, and does not parse
ASTs or choose indicator implementations. Capability changes cannot invalidate
recovery of an already accepted job by key. The baseline S1 reports refresh
false; refresh therefore fails clearly until the S1 v0.3 dependency is ready.

In a batch, the expected parent is persisted before the ingestion call. Ingest
and publish run exactly once per successful attempt; the returned revision,
including a no-op existing revision (`resolved.publication_unchanged`), is
pinned before ticker resolution and Explorer jobs. No new head is substituted on
resume. The same sorted resolved universe and explicit session are used across
Explorers. Refresh tickers may be an explicit subset of the screening universe;
no extra tickers or dates are inferred. `allow_partial` remains false. S1 warnings
and bounded job summaries remain in the ingest/publish step records; the
coordinator does not upgrade data-quality eligibility.

On partial failure, unsubmitted descendants are marked `blocked`; independent
Explorers continue by default. `resume --retry-failed` creates a new attempt only
for retryable terminal failures, retaining successful steps and original payloads.
For stale parent, unsupported capabilities/provider, and recognized invalid
input or nonretryable quality/conflict errors, use a corrected, explicit new
experiment (new `submission_id` UUID). Do not repin an existing experiment.
Unknown terminal error codes retain the existing explicit-retry behavior; they
are never automatically retried. Uncertain network/timeout results still recover
by the same operation/key. For new invocations that formerly omitted nested mode
and implicitly backfilled, specify `mode: backfill` to preserve that behavior.

## Evidence and limitations

See [QA_V03.md](QA_V03.md) for baseline verification, executed tests, live gates,
reproduction commands and integration-lead scenarios. See
[DEPENDENCIES.md](DEPENDENCIES.md) for dependency notes. The local test run passed
47 cases (4 baseline assertions, 43 added cases). The original four baseline
cases also passed on the unchanged accepted source before editing. Python
3.12, psycopg, PostgreSQL and Docker were unavailable in this runtime; the real
persistence suite failed collection, not passed. No live S1/S2 refresh, real data,
root integration or performance result is claimed. The provisional direct pins
remain unchanged; isolated dependency installation and pip check remain required.
This is an offline implementation candidate for lead review, not a v0.3 release.

## v0.4 historical research (P0 candidate)

Use the existing historical `research` command, not a batch of single-date
screens. The default is still strict. `examples/research-price-series.json`
contains the shared handoff's example; replace the placeholder version UUID
with an actual immutable S2 registration result. Explicitly approve online
provider access and use a separately named, lead-controlled UAT stack before
running this example. It requests only the two stated tickers and stated date
interval; the Coordinator never broadens the universe or requested dates.

- `refresh.action_policy`: `refuse` (old default) or `allow_reported` (Yahoo
  only). An explicit field is passed through exactly; omission does not add
  a default field. Explicit Yahoo policies require the new provider capability
  list. This is not approval to ingest from Yahoo or proof of action coverage.
- Top-level `research_mode` on `research`, `backtest` or `forward`: `strict`
  (default) or `price_series`. Explicit strict is canonicalized to omission for
  new configs; a nested `execution.research_mode` must agree with the effective
  top-level choice. Nested-only `price_series` is rejected: explicitly opt in
  at the top level. A price-series research request must include B and/or C.
- Explicit price-series is sent only to S3 execution and Pack C. Pack B uses
  the S3 artifact; neither A nor B evaluation receives a user override.
  Capability mismatches fail the affected new operation, without fallback.
- The same signal run and pinned dataset feed all requested packs. Missing or
  ineligible instruments remain producer-owned outcomes, never silently
  excluded. `complete` means requested jobs succeeded, not that every
  instrument was eligible. `inspect` shows the frozen policy, job warnings,
  producer summaries (including available counts/reasons), result IDs and
  capability/version metadata; no coverage certification is inferred.
- Price-series simulations are hypothetical arithmetic on the supplied price
  series. They are **not** real share ownership, corporate-action accounting,
  verified total returns, or executable returns. Split/dividend discontinuities
  and retrospective provider data can affect arithmetic. Keep strict results
  as the regression oracle. New price-series jobs retrieve the producer's
  detailed summary if a terminal compact POST envelope lacks it.

```powershell
# Run only after lead approves the disposable online UAT and data use.
python -m coordinator --deadline 600 research --config examples/research-price-series.json
python -m coordinator inspect --experiment ACTUAL_EXPERIMENT_UUID
python -m coordinator --deadline 600 resume --experiment ACTUAL_EXPERIMENT_UUID
# For a deliberately new experiment, set a new submission_id UUID in JSON.
# For retryable terminal failures only:
python -m coordinator --deadline 600 resume --experiment ACTUAL_EXPERIMENT_UUID --retry-failed
```

For a strict control on **the same** pinned inputs, copy
`examples/research-strict-compare.json`, replace its placeholder signal UUID
with the actual successful signal_run_id from the first experiment, and keep
the dates, execution and horizons identical. No refresh, new head or strategy
registration occurs. Compare eligibility/warnings manually; do not use S4
comparison to mix strict and price-series policies. No-op ingestion may return
the old revision; stale parent or historical reconciliation failure is not a
reason to repin or retry the same frozen configuration. Use a corrected new
experiment and explicit `submission_id` where required. The existing S1 error
`ACTION_RECONCILIATION_REQUIRED` and any `*_RECONCILIATION_REQUIRED` error are
nonretryable; lead must confirm the exact new S1 changed-history error code.

### Optional local CSV retrieval — lead approval required

The new `export` CLI implements the separate presentation consumer design in
[PRESENTATION_V04.md](PRESENTATION_V04.md). It requires `RESEARCH_DSN` for the
existing Coordinator-owned manifest and a **different** `RESEARCH_PRESENTATION_DSN`
for the proposed nonprivileged `research_presentation` login. The integration
lead must approve/provision this role and its published-view grants. No grants
have been added. Without approved credentials the command fails closed. The
existing local UAT export process is the fallback; do not use an owner or
superuser login for display.

```powershell
# After role and external export directory have been approved/configured:
python -m coordinator export --experiment ACTUAL_EXPERIMENT_UUID --table coverage --filename coverage.csv
python -m coordinator export --experiment ACTUAL_EXPERIMENT_UUID --table pack-C-metrics --limit 1000 --offset 0 --filename pack-c-page-1.csv
```

See `python -m coordinator export --help` for the table allowlist. File content
stays local outside Git; stdout contains only bounded page metadata. Successful
artifacts in a partial experiment are exportable; failed/blocked artifacts are
not. Refresh-only manifests without a pinned universe use `inspect` instead.

See [QA_V04.md](QA_V04.md) for executed results and remaining acceptance gates.
P1 Streamlit and RAG work has not started. No runtime dependency or migrations
were changed. The historical Coordinator package/build label (0.2.0) is retained
for baseline compatibility; producer implementation/build/lock versions remain
recorded in the existing step metadata. The v0.4 patch and QA identify this
implementation checkpoint; no old experiment manifests are rewritten.
