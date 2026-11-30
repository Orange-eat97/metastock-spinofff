BEGIN;
CREATE SCHEMA IF NOT EXISTS research_private AUTHORIZATION research_owner;
REVOKE ALL ON SCHEMA research_private FROM PUBLIC;
CREATE TABLE research_private.experiments (
 id uuid PRIMARY KEY, config_hash text UNIQUE NOT NULL, config jsonb NOT NULL,
 manifest jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE research_private.attempt_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 experiment_id uuid NOT NULL REFERENCES research_private.experiments(id),
 snapshot jsonb NOT NULL, recorded_at timestamptz NOT NULL DEFAULT now());
REVOKE ALL ON ALL TABLES IN SCHEMA research_private FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA research_private FROM PUBLIC;
GRANT USAGE ON SCHEMA research_private TO coordinator_runtime;
GRANT SELECT,INSERT,UPDATE ON research_private.experiments TO coordinator_runtime;
GRANT SELECT,INSERT ON research_private.attempt_events TO coordinator_runtime;
GRANT USAGE ON SEQUENCE research_private.attempt_events_id_seq TO coordinator_runtime;
COMMIT;
-- coordinator_runtime deliberately has no DELETE, DDL, private service access,
-- or bulk market-data access.
