"""Coordinator acceptance against the real services and durable PostgreSQL store."""
import copy
import os
from uuid import uuid4

import pytest

from coordinator.adapters import HTTP, Postgres
from coordinator.engine import Engine, Pending, validate


DSN = os.getenv("RESEARCH_TEST_DSN")
URLS = {
    "market": os.getenv("MARKET_URL", "http://127.0.0.1:8001"),
    "signal": os.getenv("SIGNAL_URL", "http://127.0.0.1:8002"),
    "backtest": os.getenv("BACKTEST_URL", "http://127.0.0.1:8003"),
    "evaluation": os.getenv("EVALUATION_URL", "http://127.0.0.1:8004"),
}
pytestmark = pytest.mark.skipif(
    not DSN, reason="requires the isolated integrated Coordinator runtime DSN"
)


STRATEGY_A = {
    "name": "coordinator-golden-a",
    "semantics_version": "explorer-1",
    "entry": {"call": "eq", "args": [{"field": "close"}, {"literal": 10}]},
    "exit": {"call": "eq", "args": [{"field": "close"}, {"literal": 12}]},
    "outputs": {"close": {"field": "close"}},
}
STRATEGY_B = {
    "name": "coordinator-golden-b",
    "semantics_version": "explorer-1",
    "entry": {"call": "eq", "args": [{"field": "close"}, {"literal": 12}]},
    "exit": None,
    "outputs": {"close": {"field": "close"}},
}
EXECUTION = {
    "mode": "independent_long",
    "initial_cash": "1000",
    "quantity": 10,
    "target_return": "0.20",
    "use_exit_signal": True,
    "max_holding_sessions": None,
    "commission_fixed": "0",
    "commission_rate": "0",
    "slippage_bps": "0",
    "fill_policy": "next_session_open",
    "end_policy": "mark_to_market",
}


class LoseFirstResponse(HTTP):
    """Accept one real POST, then emulate a transport loss before persistence."""

    def __init__(self, urls):
        super().__init__(urls, seconds=60)
        self.lost = False

    def submit(self, service, operation, envelope):
        result = super().submit(service, operation, envelope)
        if not self.lost:
            self.lost = True
            raise Pending("TEST_RESPONSE_LOST")
        return result


def create(store, config):
    return store.create(validate(config))


def test_coordinator_research_recovery_and_pinned_batch():
    store = Postgres(DSN)
    lossy = LoseFirstResponse(URLS)
    try:
        research = {
            "mode": "research",
            "submission_id": str(uuid4()),
            "market_revision": "head_at_submission",
            "tickers": ["GOLD"],
            "start_date": "2024-07-01",
            "end_date": "2024-07-03",
            "as_of": "2024-07-01",
            "strategy": STRATEGY_A,
            "diagnostics": True,
            "packs": ["A", "B", "C"],
            "execution": EXECUTION,
            "horizons": [1, 2],
        }
        research_id = create(store, research)
        with pytest.raises(Pending, match="TEST_RESPONSE_LOST"):
            Engine(store, lossy).run(research_id)
        interrupted = store.load(research_id)
        assert interrupted["state"] == "running"
        assert interrupted["steps"]["register"]["state"] == "submitted"
        assert "run_id" not in interrupted["steps"]["register"]
    finally:
        lossy.http.close()

    resumed_http = HTTP(URLS, seconds=60)
    try:
        completed = Engine(store, resumed_http).run(research_id)
        assert completed["state"] == "complete"
        pinned = completed["resolved"]["market_revision"]
        assert isinstance(pinned, int) and pinned > 0
        expected = {
            "register", "explorer/0/signals", "explorer/0/screen",
            "explorer/0/A", "explorer/0/backtest", "explorer/0/B",
            "explorer/0/C",
        }
        assert expected <= completed["steps"].keys()
        assert all(completed["steps"][key]["state"] == "succeeded" for key in expected)
        assert completed["steps"]["register"]["attempt"] == 1
        assert completed["steps"]["explorer/0/signals"]["envelope"]["payload"]["market_revision"] == pinned
        assert completed["steps"]["explorer/0/backtest"]["envelope"]["payload"]["market_revision"] == pinned

        before = copy.deepcopy(completed)
        recovered = Engine(store, resumed_http).run(research_id)
        assert recovered == before

        strategy_a = completed["steps"]["register"]["result_ids"]["strategy_version_id"]
        registration_id = create(
            store,
            {
                "mode": "register",
                "submission_id": str(uuid4()),
                "strategy": STRATEGY_B,
            },
        )
        registration = Engine(store, resumed_http).run(registration_id)
        assert registration["state"] == "complete"
        strategy_b = registration["steps"]["register"]["result_ids"]["strategy_version_id"]
        assert strategy_a != strategy_b

        batch_id = create(
            store,
            {
                "mode": "batch_screen",
                "submission_id": str(uuid4()),
                "market_revision": pinned,
                "tickers": ["GOLD"],
                "as_of": "2024-07-01",
                "strategy_version_ids": [strategy_a, strategy_b],
                "diagnostics": True,
                "evaluate_screening": True,
                "continue_on_independent_failure": True,
            },
        )
        batch = Engine(store, resumed_http).run(batch_id)
        assert batch["state"] == "complete"
        assert batch["resolved"]["market_revision"] == pinned
        signal_ids = []
        screening_ids = []
        for index in (0, 1):
            signal_step = batch["steps"][f"explorer/{index}/signals"]
            screen_step = batch["steps"][f"explorer/{index}/screen"]
            assert signal_step["state"] == "succeeded"
            assert screen_step["state"] == "succeeded"
            assert batch["steps"][f"explorer/{index}/A"]["state"] == "succeeded"
            assert signal_step["envelope"]["payload"]["market_revision"] == pinned
            signal_ids.append(signal_step["result_ids"]["signal_run_id"])
            screening_ids.append(screen_step["result_ids"]["screening_run_id"])
        assert len(set(signal_ids)) == 2
        assert len(set(screening_ids)) == 2

        batch_before = copy.deepcopy(batch)
        assert Engine(store, resumed_http).run(batch_id) == batch_before
    finally:
        resumed_http.http.close()
        store.db.close()
