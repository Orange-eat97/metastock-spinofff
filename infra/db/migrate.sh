#!/bin/sh
set -eu

export PGPASSWORD="$POSTGRES_PASSWORD"
PSQL="psql -v ON_ERROR_STOP=1 -h $PGHOST -p $PGPORT -U $POSTGRES_USER -d $POSTGRES_DB"

$PSQL \
  -v market_runtime_password="$MARKET_RUNTIME_PASSWORD" \
  -v signal_runtime_password="$SIGNAL_RUNTIME_PASSWORD" \
  -v backtest_runtime_password="$BACKTEST_RUNTIME_PASSWORD" \
  -v evaluation_runtime_password="$EVALUATION_RUNTIME_PASSWORD" \
  -v coordinator_runtime_password="$COORDINATOR_RUNTIME_PASSWORD" \
  -f /workspace/infra/db/bootstrap.sql

apply_migration() {
  marker="$1"
  role="$2"
  file="$3"
  exists="$($PSQL -Atc "SELECT to_regclass('$marker') IS NOT NULL")"
  if [ "$exists" = "t" ]; then
    echo "Already applied: $file"
  else
    echo "Applying as $role: $file"
    PGOPTIONS="-c role=$role" $PSQL -f "/workspace/$file"
  fi
}

apply_migration market_private.schema_version market_owner services/market-data/migrations/001_market.sql
apply_migration signal_private.schema_version signal_owner services/signal/migrations/001_signal.sql
apply_migration backtest_private.jobs backtest_owner services/backtest/migrations/001_initial.sql
apply_migration evaluation_private.jobs evaluation_owner services/evaluation/migrations/001_evaluation.sql
apply_migration research_private.experiments research_owner coordinator/migrations/001_research.sql

echo "All database migrations are ready."

