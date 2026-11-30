-- Run as signal_owner, after infrastructure creates roles and market views.
BEGIN;
CREATE SCHEMA signal_private AUTHORIZATION signal_owner;
CREATE SCHEMA signal_read AUTHORIZATION signal_owner;
REVOKE ALL ON SCHEMA signal_private, signal_read FROM PUBLIC;
SET LOCAL search_path TO signal_private, pg_catalog;
CREATE TABLE schema_version(version integer PRIMARY KEY);
INSERT INTO schema_version VALUES (1);
CREATE TABLE jobs (
 run_id uuid PRIMARY KEY, operation text NOT NULL,
 idempotency_key text NOT NULL, request_id uuid NOT NULL,
 canonical_payload jsonb NOT NULL, request_hash text NOT NULL,
 status text NOT NULL CHECK(status IN ('pending','running','succeeded','failed')),
 submitted_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz,
 worker_token uuid, heartbeat_at timestamptz,
 result_ids jsonb NOT NULL DEFAULT '{}', warnings jsonb NOT NULL DEFAULT '[]', error jsonb,
 summary jsonb NOT NULL DEFAULT '{}', UNIQUE(operation,idempotency_key)
);
CREATE INDEX jobs_pending ON jobs(submitted_at,run_id) WHERE status='pending';
CREATE TABLE strategies (
 strategy_id uuid PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE strategy_versions (
 strategy_version_id uuid PRIMARY KEY, strategy_id uuid NOT NULL REFERENCES strategies,
 job_id uuid NOT NULL REFERENCES jobs, name text NOT NULL,
 canonical_ast jsonb NOT NULL, strategy_hash text NOT NULL, semantics_version text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX strategy_history ON strategy_versions(strategy_id,created_at DESC,strategy_version_id);
CREATE TABLE signal_runs (
 signal_run_id uuid PRIMARY KEY REFERENCES jobs,
 strategy_version_id uuid NOT NULL REFERENCES strategy_versions,
 market_revision bigint NOT NULL, universe jsonb NOT NULL, start_date date NOT NULL, end_date date NOT NULL,
 initialisation jsonb NOT NULL DEFAULT '{}', input_basis jsonb NOT NULL DEFAULT '{}',
 implementation_version text NOT NULL, semantics_version text NOT NULL, config_hash text NOT NULL,
 strategy_hash text NOT NULL, diagnostics boolean NOT NULL, backend jsonb NOT NULL,
 build text NOT NULL, dependency_digest text NOT NULL,
 warnings jsonb NOT NULL DEFAULT '[]', coverage jsonb NOT NULL DEFAULT '{}',
 CHECK(start_date<=end_date)
);
CREATE TABLE signal_rows (
 signal_run_id uuid NOT NULL REFERENCES signal_runs,
 instrument_id bigint NOT NULL, session_date date NOT NULL,
 entry_signal boolean, exit_signal boolean, data_status text NOT NULL,
 reason text, outputs jsonb NOT NULL,
 PRIMARY KEY(signal_run_id,instrument_id,session_date),
 CHECK((data_status='valid' AND entry_signal IS NOT NULL AND reason IS NULL) OR
       (data_status='unavailable' AND entry_signal IS NULL AND reason IS NOT NULL))
);
CREATE INDEX signal_by_session ON signal_rows(signal_run_id,session_date,instrument_id);
CREATE TABLE condition_rows (
 signal_run_id uuid NOT NULL, instrument_id bigint NOT NULL, session_date date NOT NULL,
 node_id text NOT NULL, value_bool boolean, value_num float8, status text NOT NULL, reason text,
 PRIMARY KEY(signal_run_id,instrument_id,session_date,node_id),
 FOREIGN KEY(signal_run_id,instrument_id,session_date) REFERENCES signal_rows,
 CHECK(value_num IS NULL OR (value_num > '-Infinity'::float8 AND value_num < 'Infinity'::float8)),
 CHECK(value_bool IS NULL OR value_num IS NULL)
);
CREATE INDEX condition_by_session ON condition_rows(signal_run_id,session_date,instrument_id,node_id);
CREATE TABLE screening_runs (
 screening_run_id uuid PRIMARY KEY REFERENCES jobs,
 signal_run_id uuid NOT NULL REFERENCES signal_runs, as_of date NOT NULL,
 counts jsonb NOT NULL, warnings jsonb NOT NULL, config_hash text NOT NULL,
 implementation_version text NOT NULL, build text NOT NULL, dependency_digest text NOT NULL,
 sort_output text, descending boolean NOT NULL
);
CREATE TABLE screening_rows (
 screening_run_id uuid NOT NULL REFERENCES screening_runs,
 instrument_id bigint NOT NULL, as_of date NOT NULL, status text NOT NULL CHECK(status IN ('passed','rejected','unavailable')),
 outputs jsonb NOT NULL, reason text, sort_rank integer NOT NULL,
 PRIMARY KEY(screening_run_id,instrument_id), UNIQUE(screening_run_id,sort_rank)
);
CREATE VIEW signal_read.strategy_versions_v1 AS
 SELECT s.strategy_version_id,s.strategy_id,s.name,s.canonical_ast,s.strategy_hash,s.semantics_version,s.created_at
 FROM strategy_versions s JOIN jobs j ON j.run_id=s.job_id WHERE j.status='succeeded';
CREATE VIEW signal_read.signal_runs_v1 AS
 SELECT s.signal_run_id,s.strategy_version_id,s.market_revision,s.universe,s.start_date,s.end_date,
 s.initialisation,s.input_basis,s.implementation_version,s.semantics_version,s.config_hash,s.warnings,
 s.strategy_hash,s.diagnostics,s.backend,s.build,s.dependency_digest,s.coverage
 FROM signal_runs s JOIN jobs j ON j.run_id=s.signal_run_id WHERE j.status='succeeded';
CREATE VIEW signal_read.signals_v1 AS
 SELECT s.signal_run_id,s.instrument_id,s.session_date,s.entry_signal,s.exit_signal,s.data_status,s.reason,s.outputs
 FROM signal_rows s JOIN jobs j ON j.run_id=s.signal_run_id WHERE j.status='succeeded';
CREATE VIEW signal_read.condition_results_v1 AS
 SELECT s.signal_run_id,s.instrument_id,s.session_date,s.node_id,s.value_bool,s.value_num,s.status,s.reason
 FROM condition_rows s JOIN jobs j ON j.run_id=s.signal_run_id WHERE j.status='succeeded';
CREATE VIEW signal_read.screening_runs_v1 AS
 SELECT s.screening_run_id,s.signal_run_id,s.as_of,s.counts,s.warnings,s.config_hash,s.implementation_version,
 s.build,s.dependency_digest,s.sort_output,s.descending
 FROM screening_runs s JOIN jobs j ON j.run_id=s.screening_run_id WHERE j.status='succeeded';
CREATE VIEW signal_read.screening_results_v1 AS
 SELECT s.screening_run_id,s.instrument_id,s.as_of,s.status,s.outputs,s.reason,s.sort_rank
 FROM screening_rows s JOIN jobs j ON j.run_id=s.screening_run_id WHERE j.status='succeeded';
REVOKE ALL ON ALL TABLES IN SCHEMA signal_private,signal_read FROM PUBLIC;
GRANT USAGE ON SCHEMA signal_private TO signal_runtime;
GRANT SELECT ON schema_version TO signal_runtime;
GRANT SELECT,INSERT,UPDATE ON jobs,signal_runs TO signal_runtime;
GRANT SELECT,INSERT ON strategies,strategy_versions,signal_rows,condition_rows,screening_runs,screening_rows TO signal_runtime;
GRANT USAGE ON SCHEMA signal_read TO signal_runtime,backtest_runtime,evaluation_runtime,coordinator_runtime;
GRANT SELECT ON signal_read.strategy_versions_v1,signal_read.signal_runs_v1,signal_read.screening_runs_v1
 TO signal_runtime,backtest_runtime,evaluation_runtime,coordinator_runtime;
GRANT SELECT ON signal_read.signals_v1,signal_read.screening_results_v1,signal_read.condition_results_v1
 TO signal_runtime,backtest_runtime,evaluation_runtime;
COMMIT;
