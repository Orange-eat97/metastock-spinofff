"""Coordinator persistence, locking, and least-privilege checks on real PostgreSQL."""
import os
from uuid import uuid4

import psycopg
import pytest

from coordinator.adapters import Postgres
from coordinator.engine import Pending


DSN = os.getenv("RESEARCH_TEST_DSN")
pytestmark = pytest.mark.skipif(
    not DSN, reason="requires isolated integrated coordinator runtime DSN"
)


def test_manifest_locking_and_permissions():
    first = Postgres(DSN)
    second = Postgres(DSN)
    try:
        config = {
            "mode": "register",
            "submission_id": str(uuid4()),
            "strategy": {
                "name": "db-probe",
                "semantics_version": "explorer-1",
                "entry": {"literal": True},
                "exit": None,
                "outputs": {},
            },
        }
        experiment_id = first.create(config)
        manifest = first.load(experiment_id)
        assert manifest["config"] == config
        manifest["state"] = "running"
        first.save(experiment_id, manifest)
        assert first.load(experiment_id)["state"] == "running"

        with first.lock(experiment_id):
            with pytest.raises(Pending, match="EXPERIMENT_LOCKED"):
                with second.lock(experiment_id):
                    pass

        conn = first.db
        assert conn.execute("SELECT current_user").fetchone()["current_user"] == "coordinator_runtime"
        assert not conn.execute(
            "SELECT rolsuper FROM pg_roles WHERE rolname=current_user"
        ).fetchone()["rolsuper"]
        for relation in (
            "market_read.published_datasets_v1",
            "market_read.instruments_v1",
            "market_read.sessions_v1",
            "signal_read.strategy_versions_v1",
            "signal_read.signal_runs_v1",
            "signal_read.screening_runs_v1",
            "backtest_read.runs_v1",
            "evaluation_read.runs_v1",
        ):
            assert conn.execute(
                "SELECT has_table_privilege(current_user,%s,'SELECT')", (relation,)
            ).fetchone()["has_table_privilege"]
        for relation in (
            "market_read.daily_ohlcv_v1",
            "market_read.coverage_v1",
            "signal_read.signals_v1",
            "backtest_read.equity_v1",
            "evaluation_read.metrics_v1",
        ):
            assert not conn.execute(
                "SELECT has_table_privilege(current_user,%s,'SELECT')", (relation,)
            ).fetchone()["has_table_privilege"]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM market_private.bar_revisions LIMIT 1")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM research_private.experiments WHERE id=%s", (experiment_id,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("CREATE TABLE research_private.illegal(id integer)")
    finally:
        first.db.close()
        second.db.close()

