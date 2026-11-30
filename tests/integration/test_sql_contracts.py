"""Machine-readable published schema and cross-role permission checks."""
import os

import psycopg
import pytest


ADMIN = os.getenv("QA_ADMIN_DSN")
pytestmark = pytest.mark.skipif(not ADMIN, reason="requires isolated QA admin DSN")


EXPECTED = {
    ("market_read", "daily_ohlcv_v1"): {
        "instrument_id", "session_date", "open", "high", "low", "close",
        "volume", "price_basis", "source", "valid_from_rev", "valid_to_rev",
    },
    ("signal_read", "signals_v1"): {
        "signal_run_id", "instrument_id", "session_date", "entry_signal",
        "exit_signal", "data_status", "reason", "outputs",
    },
    ("backtest_read", "equity_v1"): {
        "backtest_run_id", "instrument_id", "session_date", "cash", "quantity",
        "mark_price", "market_value", "equity",
    },
    ("evaluation_read", "metrics_v1"): {
        "evaluation_run_id", "scope_key", "metric_name", "horizon_sessions",
        "instrument_id", "value", "unit", "sample_count", "status", "reason",
    },
}


def privilege(conn, role, relation, operation="SELECT"):
    return conn.execute(
        "SELECT has_table_privilege(%s,%s,%s)", (role, relation, operation)
    ).fetchone()[0]


def test_columns_and_role_matrix():
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        for (schema, view), required in EXPECTED.items():
            actual = {
                row[0]
                for row in conn.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s",
                    (schema, view),
                )
            }
            assert required <= actual, ((schema, view), required - actual)

        for role in (
            "market_runtime", "signal_runtime", "backtest_runtime",
            "evaluation_runtime", "coordinator_runtime",
        ):
            assert not conn.execute(
                "SELECT rolsuper FROM pg_roles WHERE rolname=%s", (role,)
            ).fetchone()[0]

        assert privilege(conn, "signal_runtime", "market_read.daily_ohlcv_v1")
        assert privilege(conn, "backtest_runtime", "market_read.daily_ohlcv_v1")
        assert privilege(conn, "backtest_runtime", "signal_read.signals_v1")
        assert privilege(conn, "evaluation_runtime", "market_read.daily_ohlcv_v1")
        assert privilege(conn, "evaluation_runtime", "signal_read.signals_v1")
        assert privilege(conn, "evaluation_runtime", "backtest_read.equity_v1")
        assert privilege(conn, "coordinator_runtime", "market_read.published_datasets_v1")
        assert privilege(conn, "coordinator_runtime", "market_read.instruments_v1")
        assert privilege(conn, "coordinator_runtime", "market_read.sessions_v1")
        assert not privilege(conn, "coordinator_runtime", "market_read.daily_ohlcv_v1")
        assert not privilege(conn, "coordinator_runtime", "market_read.coverage_v1")
        assert not privilege(conn, "coordinator_runtime", "signal_read.signals_v1")
        assert not privilege(conn, "coordinator_runtime", "backtest_read.equity_v1")
        assert not privilege(conn, "coordinator_runtime", "evaluation_read.metrics_v1")

        for role, relation in (
            ("signal_runtime", "market_private.bar_revisions"),
            ("backtest_runtime", "signal_private.signal_rows"),
            ("evaluation_runtime", "backtest_private.equity"),
            ("coordinator_runtime", "market_private.bar_revisions"),
        ):
            assert not privilege(conn, role, relation)
            assert not privilege(conn, role, relation, "INSERT")
            assert not privilege(conn, role, relation, "UPDATE")
            assert not privilege(conn, role, relation, "DELETE")

