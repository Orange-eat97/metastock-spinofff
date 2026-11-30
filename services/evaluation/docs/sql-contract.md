# Evaluation SQL v1

The migration `migrations/001_evaluation.sql` is executable column/type authority; these views are read-only and successful-publication-only. All fields required unless marked `?`. UUID run and comparison IDs are also durable job IDs. No direct upstream private reads. Dates are exchange-local sessions; timestamptz operational times. Monetary prices numeric(38,12); floats finite. No implicit ordering.

| View | Key | Published columns |
|---|---|---|
| evaluation_read.runs_v1 | evaluation_run_id | evaluation_run_id uuid, pack text A/B/C, input_run_id uuid, market_revision bigint, metric_set_version text, config jsonb, config_hash text, implementation_version text, warnings jsonb, summary jsonb; additive build_id text, dependency_lock_digest text, created_at timestamptz |
| evaluation_read.metrics_v1 | evaluation_run_id, scope_key, metric_name, horizon_sessions | evaluation_run_id uuid, scope_key text, metric_name text, horizon_sessions integer, instrument_id bigint?, value float8?, unit text, sample_count bigint?, status text, reason text?, provenance jsonb |
| evaluation_read.forward_events_v1 | evaluation_run_id, instrument_id, signal_session, horizon_sessions | evaluation_run_id uuid, instrument_id bigint, signal_session date, horizon_sessions integer, entry_session date?, endpoint_session date?, entry_price numeric(38,12)?, endpoint_price numeric(38,12)?, return_fraction float8?, mfe_fraction float8?, mae_fraction float8?, status text, reason text? |
| evaluation_read.comparisons_v1 | comparison_id | comparison_id uuid, evaluation_ids jsonb, policy jsonb, summary jsonb, created_at timestamptz |

Scope keys: `universe` or `instrument:<canonical bigint>`; horizon 0 = non-horizon metric. Baseline scope reserved, not advertised. `status=ok` requires finite value and null reason; `undefined`/`not_available` require null value and reason (zero_denominator, insufficient_observations, zero_variance, no_losses, no_closed_trades, missing_input, non_finite, unknown_calendar, or upstream reason for unavailable instrument). Event status valid/unavailable/right_censored. Reasons: delisted, unknown_calendar, incomplete_calendar, missing_coverage_boundary, beyond_revision_boundary, unsupported_price_basis, unknown_action_coverage, corporate_action, missing_or_invalid_bar, zero_volume_entry, non_finite. `config` stores exact admitted input, upstream manifests, dataset identity and comparison dimensions; hash canonical sorted JSON. `provenance` documents native metric versions.

```sql
SELECT scope_key, metric_name, horizon_sessions, value, unit, sample_count, status, reason
FROM evaluation_read.metrics_v1
WHERE evaluation_run_id = %(evaluation_run_id)s
ORDER BY scope_key, horizon_sessions, metric_name;
```

```sql
SELECT instrument_id, signal_session, horizon_sessions, entry_session, endpoint_session,
       entry_price, endpoint_price, return_fraction, mfe_fraction, mae_fraction, status, reason
FROM evaluation_read.forward_events_v1
WHERE evaluation_run_id = %(evaluation_run_id)s AND instrument_id = ANY(%(instrument_ids)s)
ORDER BY instrument_id, signal_session, horizon_sessions;
```

Owner creates schema/views and grants SELECT to evaluation runtime; coordinator only gets manifest/comparison summary. Infra must grant evaluation runtime SELECT/USAGE on S1-S3 read views (including optional diagnostic views if present) and revoke public schema CREATE. No service may write another owner schema or own published view. Migration runtime is not superuser or owner. No retention deletion implemented.
