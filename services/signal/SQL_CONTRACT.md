# S2 published SQL v1

Owner signal_owner; runtime signal_runtime. Published views use owner rights.
Views expose only rows whose owning job succeeded; failed/pending/running
staging is invisible. No write or DDL privileges for consumers. No ordering
guaranteed; use ORDER BY explicitly. All fields non-null except '?'.

- strategy_versions_v1: strategy_version_id uuid [PK], strategy_id uuid,
  name text, canonical_ast jsonb, strategy_hash text (SHA-256), semantics_version
  text, created_at timestamptz UTC.
- signal_runs_v1: signal_run_id uuid [PK], strategy_version_id uuid,
  market_revision bigint, universe jsonb (sorted unique integer IDs),
  start_date/end_date date, initialisation jsonb (ID -> actual grid start ISO
  date or null), input_basis jsonb (ID -> S1 basis), implementation_version text,
  semantics_version text, config_hash text, warnings jsonb (codes), strategy_hash
  text, diagnostics boolean, backend jsonb, build text, dependency_digest text,
  coverage jsonb (per-ID row, available and missing/unknown counts).
- signals_v1: signal_run_id uuid, instrument_id bigint, session_date date
  [composite PK]; entry_signal boolean?, exit_signal boolean?, data_status text,
  reason text?, outputs jsonb (named numbers/Booleans/null).
- screening_runs_v1: screening_run_id uuid [PK], signal_run_id uuid, as_of date,
  counts jsonb, warnings jsonb, config_hash text, implementation_version text,
  build text, dependency_digest text, sort_output text?, descending boolean.
- screening_results_v1: screening_run_id uuid, instrument_id bigint [PK],
  as_of date, status text, outputs jsonb, reason text?, sort_rank integer
  (one-based, unique within run).
- condition_results_v1: signal_run_id uuid, instrument_id bigint, session_date
  date, node_id text [PK]; value_bool boolean?, value_num float8? (reserved
  for optional numeric diagnostics, null in current version), status text,
  reason text?.

Dates are exchange session dates. Numeric indicator outputs are finite double
precision serialized as JSON numbers; ROC percentage points, OHLC USD,
volume whole shares; Boolean outputs are JSON true/false. No unknown coercion.
data_status/diagnostic status: valid (known, reason null) or unavailable
(reason missing_bar, warmup, undefined_expression). Explicit exit may be
unknown on a valid entry row. Screening: passed/rejected/unavailable;
not_applicable_session for instruments outside their lifecycle or whose
exchange has no matching session. Exactly one row per requested instrument.
Numeric sort uses valid output values first, then instrument ID tie-break;
unavailable sort values last in either direction. No implicit result order.
Condition rows are omitted unless diagnostics=true, recorded in the manifest.

Example parameterised consumer SQL:

    SELECT instrument_id, session_date, entry_signal, exit_signal, data_status, reason
    FROM signal_read.signals_v1
    WHERE signal_run_id = %(run_id)s AND session_date BETWEEN %(start)s AND %(end)s
    ORDER BY instrument_id, session_date;

    SELECT instrument_id, status, outputs, reason
    FROM signal_read.screening_results_v1
    WHERE screening_run_id = %(run_id)s ORDER BY sort_rank;

S1 reads use market_read.published_datasets_v1, instruments_v1, coverage_v1,
sessions_v1 and daily_ohlcv_v1 with pinned revision interval membership;
no S1 corporate actions consumed by S2, only coverage/basis warnings.
