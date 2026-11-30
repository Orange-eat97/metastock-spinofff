"""Requires migrations applied to real PostgreSQL and all owner roles."""
import os
import pytest
import psycopg
from backtest.adapters.postgres import db
pytestmark=pytest.mark.skipif(not os.getenv("BACKTEST_DATABASE_URL"),reason="PostgreSQL DSN not provided")

def test_roles_and_public_schema():
    with db() as conn:
        assert not conn.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()["rolsuper"]
        conn.execute("SELECT backtest_run_id,signal_run_id,market_revision FROM backtest_read.runs_v1 LIMIT 0")
        conn.execute("SELECT instrument_id,session_date,open FROM market_read.daily_ohlcv_v1 LIMIT 0")
        conn.execute("SELECT signal_run_id FROM signal_read.signal_runs_v1 LIMIT 0")
        assert not conn.execute("SELECT has_schema_privilege(current_user,'market_private','USAGE') AS allowed").fetchone()["allowed"]
        assert not conn.execute("SELECT has_schema_privilege(current_user,'signal_private','USAGE') AS allowed").fetchone()["allowed"]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM market_read.daily_ohlcv_v1 WHERE false")
