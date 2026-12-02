# Proposed dedicated presentation consumer (v0.4 P0)

Status: adapter and mock tests implemented; role, live SQL and data-use approval
pending. This document is a request to the integration lead, not an applied
migration. No coordinator-runtime grants, service-owned tables, public views,
root infrastructure or credentials change in this patch.

## Boundary and permissions

Provision a separately authenticated login named `research_presentation`
(proposed name required by the current adapter). It must have no owner role
membership, no superuser/DDL/write privileges, no private schema access and no
other service runtime credentials. `Presentation.connect` verifies role name and
nonprivileged role flags, sets `default_transaction_read_only=on` and five-second
statement timeout. Each export uses a read-only repeatable-read transaction.
Role grants are still the primary security boundary; the application checks are
not proof of least privilege. Lead should grant only USAGE on the four read
schemas and SELECT on the following existing views; no wildcard grants:

| Published schema | Allowed views |
|---|---|
| market_read | published_datasets_v1, coverage_v1 |
| signal_read | signal_runs_v1, signals_v1, condition_results_v1, screening_runs_v1, screening_results_v1 |
| backtest_read | runs_v1, instrument_results_v1, trades_v1, equity_v1 |
| evaluation_read | runs_v1, metrics_v1, forward_events_v1 |

No raw OHLCV, private tables, arbitrary SQL, DDL, provider SDK, indicator or
financial calculation. The existing `RESEARCH_DSN` is used only to load the
Coordinator-owned manifest; that connection is closed before opening the
separate presentation connection. Never reuse an owner, superuser, or
Coordinator runtime password for this role. Configure `RESEARCH_PRESENTATION_DSN`
and absolute `RESEARCH_EXPORT_DIR` locally, not in committed config. If declined,
retain the current local UAT export flow until a role is approved. No automatic
role creation, credential discovery, privilege escalation or fallback.

## Selection, lineage and pagination

The CLI accepts experiment UUID, branch index (0–49, checked against actual
experiment), fixed table name, limit (1–1,000, default 1,000), offset (0–1,000,000)
and safe CSV basename. No user-supplied run ID, SQL identifier, query or filter.
A result ID must come from a succeeded step or the experiment's explicitly reused
signal ID. Verify published dataset/hash when available, signal revision/version/
universe/date coverage, screening session/signal ID, backtest revision/signal ID/
range, and evaluation pack/input ID/revision/metric version. Scope detail reads
by pinned run/revision and, where appropriate, pinned instruments and requested
signal date range. All reads use explicit columns, parameters, deterministic
ordering and LIMIT (limit+1 to detect further rows). Producer manifests are
looked up by their unique IDs with LIMIT 2. Failed/blocked and missing manifests
refuse export; no implicit latest revision. The metric rows are scoped by the
verified evaluation run ID (aggregate rows may have NULL instrument_id).

A 1,000-row limit bounds row count, not total bytes of a single producer JSON
cell; per-row data size remains the producer's contract. Offset pagination is
bounded and deterministic for immutable published data. If the maximum offset
is reached, `has_more` may remain true but `next_offset` is null; lead should
review a different bounded/keyset export design rather than remove limits.
Exporting a completed run does not make it eligible or validate accounting.
The producer's warnings/reasons/nullable values/price basis/config/semantics are
exported as supplied. No fabricated zeros or price adjustments.

## Local files

The configured export directory must already exist, be absolute, and not be
inside a Git worktree. Only a safe `.csv` basename is accepted (no traversal,
separators, leading dot, reserved Windows device names). Exclusive creation
prevents overwrites/existing symlinks. The directory itself must be controlled
by the user, not writable by untrusted local processes. Output is UTF-8 CSV;
NULL becomes blank, JSON is serialized, formula-like text is prefixed with an
apostrophe to reduce spreadsheet injection risk. Numeric negative values remain
numeric. A file write failure may leave an incomplete local file: no success is
reported; select a new filename or remove it manually. stdout contains IDs,
row count, pagination and basename only, not result arrays or absolute paths.
Keep real data and generated files local; do not commit them or send to LLMs.

## Live acceptance requested from lead

On a disposable stack after role approval: check actual grants with the login,
assert private reads and INSERT/UPDATE/DELETE/DDL are denied, export all table
choices for strict GOLD and new synthetic unknown-coverage/price-series runs,
confirm counts/NULL/warnings and compare IDs/revision with inspected manifest.
Exercise a reused signal with a subrange, a partial B/C branch, unavailable
instruments, two pages (no overlap), mismatched lineage refusal, and CSV safe
paths. Use actual schemas and current driver; no claim that mock SQL tests
establish real SQL or security compatibility. UAT exports remain local.
