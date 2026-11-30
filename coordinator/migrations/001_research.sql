BEGIN;
CREATE SCHEMA IF NOT EXISTS research_private;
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
COMMIT;
-- Infra grants runtime USAGE on schema, SELECT/INSERT/UPDATE on experiments,
-- INSERT/SELECT on attempt_events, USAGE on its sequence. No DELETE or DDL.
