# Real PostgreSQL integration

Use a fresh disposable PostgreSQL 17 database named signal_test (never production).
As the test admin, create NOLOGIN signal_owner, LOGIN signal_runtime, LOGIN
evaluation_runtime, NOLOGIN backtest_runtime and NOLOGIN coordinator_runtime;
configure local authentication/passwords separately and grant signal_owner CREATE
on the database. Execute market_fixture.sql as admin, then execute
../../migrations/001_signal.sql as signal_owner (e.g. SET ROLE in psql).
The fixture is a minimal contract-shaped S1 stand-in, not the integrated S1 service.
Set SIGNAL_TEST_RUNTIME_DSN and SIGNAL_TEST_CONSUMER_DSN to the dedicated login
connections for signal_runtime and evaluation_runtime. Run pytest tests/integration -q.
This checks asynchronous execution, replay, pinned corrections, exact-session screening
and real-role access denial with no S1 HTTP process. Tests leave artifacts in the
disposable database. Destroy the test database only when no longer needed.
