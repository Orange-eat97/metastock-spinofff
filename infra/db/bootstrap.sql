\set ON_ERROR_STOP on

SELECT format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION', role_name)
FROM (VALUES ('market_owner'),('signal_owner'),('backtest_owner'),('evaluation_owner'),('research_owner')) AS owners(role_name)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=role_name)
\gexec

SELECT format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L', role_name, role_password)
FROM (VALUES
  ('market_runtime', :'market_runtime_password'),
  ('signal_runtime', :'signal_runtime_password'),
  ('backtest_runtime', :'backtest_runtime_password'),
  ('evaluation_runtime', :'evaluation_runtime_password'),
  ('coordinator_runtime', :'coordinator_runtime_password')
) AS runtimes(role_name,role_password)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=role_name)
\gexec

SELECT format('ALTER ROLE %I PASSWORD %L', role_name, role_password)
FROM (VALUES
  ('market_runtime', :'market_runtime_password'),
  ('signal_runtime', :'signal_runtime_password'),
  ('backtest_runtime', :'backtest_runtime_password'),
  ('evaluation_runtime', :'evaluation_runtime_password'),
  ('coordinator_runtime', :'coordinator_runtime_password')
) AS runtimes(role_name,role_password)
\gexec

SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database())
\gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO market_runtime,signal_runtime,backtest_runtime,evaluation_runtime,coordinator_runtime', current_database())
\gexec
SELECT format('GRANT CREATE ON DATABASE %I TO market_owner,signal_owner,backtest_owner,evaluation_owner,research_owner', current_database())
\gexec
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

