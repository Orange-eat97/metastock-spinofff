-- Execute as evaluation_owner (non-superuser migration role), after bootstrap.
-- Bootstrap supplies evaluation_runtime and coordinator_runtime roles.
BEGIN;
CREATE SCHEMA IF NOT EXISTS evaluation_private;
CREATE SCHEMA IF NOT EXISTS evaluation_read;
REVOKE ALL ON SCHEMA evaluation_private, evaluation_read FROM PUBLIC;
CREATE TABLE IF NOT EXISTS evaluation_private.jobs (
 run_id uuid PRIMARY KEY, operation text NOT NULL CHECK (operation IN ('screening-evaluations','backtest-evaluations','forward-evaluations','comparisons')),
 idempotency_key text NOT NULL, request_id uuid NOT NULL, canonical_payload jsonb NOT NULL, request_hash text NOT NULL,
 admitted_config jsonb NOT NULL, status text NOT NULL CHECK (status IN ('pending','running','succeeded','failed')),
 submitted_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz,
 worker_token uuid, heartbeat_at timestamptz, result_ids jsonb NOT NULL DEFAULT '{}', warnings jsonb NOT NULL DEFAULT '[]', error jsonb,
 summary jsonb NOT NULL DEFAULT '{}', UNIQUE(operation,idempotency_key)
);
CREATE INDEX IF NOT EXISTS evaluation_jobs_pending ON evaluation_private.jobs(submitted_at,run_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS evaluation_private.runs (
 evaluation_run_id uuid PRIMARY KEY REFERENCES evaluation_private.jobs(run_id), pack text NOT NULL CHECK(pack IN ('A','B','C')),
 input_run_id uuid NOT NULL, market_revision bigint NOT NULL, metric_set_version text NOT NULL,
 config jsonb NOT NULL, config_hash text NOT NULL, implementation_version text NOT NULL,
 build_id text NOT NULL, dependency_lock_digest text NOT NULL, warnings jsonb NOT NULL, summary jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS evaluation_private.metrics (
 evaluation_run_id uuid NOT NULL REFERENCES evaluation_private.jobs(run_id), scope_key text NOT NULL,
 instrument_id bigint, metric_name text NOT NULL, horizon_sessions integer NOT NULL CHECK(horizon_sessions BETWEEN 0 AND 252),
 value float8 CHECK(value > '-Infinity'::float8 AND value < 'Infinity'::float8), unit text NOT NULL,
 sample_count bigint CHECK(sample_count>=0), status text NOT NULL CHECK(status IN ('ok','undefined','not_available')), reason text,
 provenance jsonb NOT NULL DEFAULT '{}',
 CHECK((status='ok' AND value IS NOT NULL AND reason IS NULL) OR (status<>'ok' AND value IS NULL AND reason IS NOT NULL)),
 PRIMARY KEY(evaluation_run_id,scope_key,metric_name,horizon_sessions)
);
CREATE TABLE IF NOT EXISTS evaluation_private.forward_events (
 evaluation_run_id uuid NOT NULL REFERENCES evaluation_private.jobs(run_id), instrument_id bigint NOT NULL,
 signal_session date NOT NULL, horizon_sessions integer NOT NULL CHECK(horizon_sessions BETWEEN 1 AND 252), entry_session date, endpoint_session date,
 entry_price numeric(38,12), endpoint_price numeric(38,12),
 return_fraction float8 CHECK(return_fraction > '-Infinity'::float8 AND return_fraction < 'Infinity'::float8),
 mfe_fraction float8 CHECK(mfe_fraction > '-Infinity'::float8 AND mfe_fraction < 'Infinity'::float8),
 mae_fraction float8 CHECK(mae_fraction > '-Infinity'::float8 AND mae_fraction < 'Infinity'::float8),
 status text NOT NULL CHECK(status IN ('valid','unavailable','right_censored')), reason text,
 CHECK((status='valid' AND reason IS NULL AND entry_session IS NOT NULL AND endpoint_session IS NOT NULL AND entry_price>0 AND endpoint_price>0 AND return_fraction IS NOT NULL AND mfe_fraction IS NOT NULL AND mae_fraction IS NOT NULL) OR
       (status<>'valid' AND reason IS NOT NULL AND return_fraction IS NULL AND mfe_fraction IS NULL AND mae_fraction IS NULL)),
 PRIMARY KEY(evaluation_run_id,instrument_id,signal_session,horizon_sessions)
);
CREATE INDEX IF NOT EXISTS evaluation_event_aggregate ON evaluation_private.forward_events(evaluation_run_id,horizon_sessions,status);
CREATE TABLE IF NOT EXISTS evaluation_private.comparisons (
 comparison_id uuid PRIMARY KEY REFERENCES evaluation_private.jobs(run_id), evaluation_ids jsonb NOT NULL, policy jsonb NOT NULL, summary jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE OR REPLACE VIEW evaluation_read.runs_v1 AS SELECT r.evaluation_run_id,r.pack,r.input_run_id,r.market_revision,r.metric_set_version,r.config,r.config_hash,r.implementation_version,r.warnings,r.summary,r.build_id,r.dependency_lock_digest,r.created_at
 FROM evaluation_private.runs r JOIN evaluation_private.jobs j ON j.run_id=r.evaluation_run_id WHERE j.status='succeeded';
CREATE OR REPLACE VIEW evaluation_read.metrics_v1 AS SELECT m.evaluation_run_id,m.scope_key,m.metric_name,m.horizon_sessions,m.instrument_id,m.value,m.unit,m.sample_count,m.status,m.reason,m.provenance
 FROM evaluation_private.metrics m JOIN evaluation_private.runs r USING(evaluation_run_id) JOIN evaluation_private.jobs j ON j.run_id=r.evaluation_run_id WHERE j.status='succeeded';
CREATE OR REPLACE VIEW evaluation_read.forward_events_v1 AS SELECT e.evaluation_run_id,e.instrument_id,e.signal_session,e.horizon_sessions,e.entry_session,e.endpoint_session,e.entry_price,e.endpoint_price,e.return_fraction,e.mfe_fraction,e.mae_fraction,e.status,e.reason
 FROM evaluation_private.forward_events e JOIN evaluation_private.runs r USING(evaluation_run_id) JOIN evaluation_private.jobs j ON j.run_id=r.evaluation_run_id WHERE j.status='succeeded';
CREATE OR REPLACE VIEW evaluation_read.comparisons_v1 AS SELECT c.comparison_id,c.evaluation_ids,c.policy,c.summary,c.created_at
 FROM evaluation_private.comparisons c JOIN evaluation_private.jobs j ON j.run_id=c.comparison_id WHERE j.status='succeeded';
REVOKE ALL ON ALL TABLES IN SCHEMA evaluation_private, evaluation_read FROM PUBLIC;
GRANT USAGE ON SCHEMA evaluation_private,evaluation_read TO evaluation_runtime;
GRANT SELECT,INSERT,UPDATE ON evaluation_private.jobs TO evaluation_runtime;
GRANT SELECT,INSERT ON evaluation_private.runs,evaluation_private.metrics,evaluation_private.forward_events,evaluation_private.comparisons TO evaluation_runtime;
GRANT SELECT ON evaluation_read.runs_v1,evaluation_read.metrics_v1,evaluation_read.forward_events_v1,evaluation_read.comparisons_v1 TO evaluation_runtime;
GRANT USAGE ON SCHEMA evaluation_read TO coordinator_runtime;
GRANT SELECT ON evaluation_read.runs_v1,evaluation_read.comparisons_v1 TO coordinator_runtime;
COMMIT;
