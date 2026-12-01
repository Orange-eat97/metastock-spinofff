"""Live Coordinator isolation when one independent Explorer branch is invalid."""

import copy
import os
from uuid import UUID, uuid4

import pytest

from coordinator.adapters import HTTP, Postgres
from coordinator.engine import Engine, validate


DSN = os.getenv("RESEARCH_TEST_DSN")
VALID_STRATEGY = os.getenv("PARTIAL_VALID_STRATEGY_VERSION_ID")
REVISION = os.getenv("PARTIAL_MARKET_REVISION")
INSTRUMENT = os.getenv("PARTIAL_INSTRUMENT_ID")
pytestmark = pytest.mark.skipif(
    not (DSN and VALID_STRATEGY and REVISION and INSTRUMENT),
    reason="requires disposable live Coordinator fixture identifiers",
)


def test_live_partial_branch_preserves_success_and_does_not_duplicate():
    valid = str(UUID(VALID_STRATEGY))
    missing = str(uuid4())
    urls = {
        "market": "http://127.0.0.1:8001",
        "signal": "http://127.0.0.1:8002",
        "backtest": "http://127.0.0.1:8003",
        "evaluation": "http://127.0.0.1:8004",
    }
    store = Postgres(DSN)
    http = HTTP(urls, seconds=120)
    try:
        config = validate(
            {
                "mode": "batch_screen",
                "submission_id": str(uuid4()),
                "market_revision": int(REVISION),
                "instrument_ids": [int(INSTRUMENT)],
                "strategy_version_ids": [valid, missing],
                "as_of": "2024-07-03",
                "diagnostics": True,
                "evaluate_screening": True,
                "continue_on_independent_failure": True,
            }
        )
        experiment = store.create(config)
        first = Engine(store, http).run(experiment)
        assert first["state"] == "partial"
        assert first["resolved"]["market_revision"] == int(REVISION)
        for suffix in ("signals", "screen", "A"):
            step = first["steps"][f"explorer/0/{suffix}"]
            assert step["state"] == "succeeded"
            assert step["attempt"] == 1
        assert first["branch_errors"]["explorer/1"] == "STRATEGY_NOT_FOUND"
        for suffix in ("signals", "screen", "A"):
            step = first["steps"][f"explorer/1/{suffix}"]
            assert step["state"] == "blocked"
            assert "envelope" not in step

        succeeded = {
            key: copy.deepcopy(value)
            for key, value in first["steps"].items()
            if value["state"] == "succeeded"
        }
        second = Engine(store, http).run(experiment)
        assert second["state"] == "partial"
        assert {
            key: value
            for key, value in second["steps"].items()
            if value["state"] == "succeeded"
        } == succeeded
    finally:
        http.http.close()
        store.db.close()
