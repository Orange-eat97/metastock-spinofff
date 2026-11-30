#!/bin/sh
set -eu

export PGPASSWORD="$POSTGRES_PASSWORD"
psql -v ON_ERROR_STOP=1 -U postgres -d "$POSTGRES_DB" \
  -v market_runtime_password="$MARKET_RUNTIME_PASSWORD" \
  -v signal_runtime_password="$SIGNAL_RUNTIME_PASSWORD" \
  -v backtest_runtime_password="$BACKTEST_RUNTIME_PASSWORD" \
  -v evaluation_runtime_password="$EVALUATION_RUNTIME_PASSWORD" \
  -v coordinator_runtime_password="$COORDINATOR_RUNTIME_PASSWORD" \
  -f /workspace/infra/db/bootstrap.sql
psql -v ON_ERROR_STOP=1 -U postgres -d "$POSTGRES_DB" \
  -f /workspace/services/signal/tests/integration/market_fixture.sql
PGOPTIONS='-c role=signal_owner' psql -v ON_ERROR_STOP=1 -U postgres -d "$POSTGRES_DB" \
  -f /workspace/services/signal/migrations/001_signal.sql

