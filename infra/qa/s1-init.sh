#!/bin/sh
set -eu

export PGHOST=/var/run/postgresql
export PGPORT=5432
export POSTGRES_USER=postgres
exec /workspace/infra/db/migrate.sh

