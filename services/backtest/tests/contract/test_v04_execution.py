"""Same pinned simulator, no action processing; actual dependency required."""
from decimal import Decimal as D
from uuid import UUID
from unittest.mock import Mock

import pytest

from backtest.adapters.backtesting_py import BacktestingPy
from backtest.adapters.market_signal_sql import MarketSignalReader
from backtest.application.simulate import simulate
from test_v03_execution import execute, ledger
from test_v03_published_inputs import PublishedFixture, DAYS, payload
from test_v04_price_series_inputs import make_basis, CORE


def gold_payload(mode=None):
    cfg = dict(initial_cash="1000", quantity=10, use_exit_signal=True)
    if mode is not None:
        cfg["research_mode"] = mode
    return payload(execution=cfg)


@pytest.mark.parametrize("basis", ["vendor_reported_unverified", "vendor_total_return_adjusted", "vendor_split_adjusted", "raw_verified"])
def test_opt_in_gold_has_exact_strict_arithmetic_and_policy_warnings(basis):
    run = UUID(int=123)
    strict_repo, relaxed_repo = Mock(), Mock()
    simulate(run, gold_payload(), MarketSignalReader(PublishedFixture()), strict_repo, BacktestingPy())
    f = PublishedFixture()
    make_basis(f, basis, action_coverage="unknown", warnings=["RETROSPECTIVE", "REPORTED_CORPORATE_ACTIONS"])
    f.action(DAYS[1], "dividend")
    simulate(run, gold_payload("price_series"), MarketSignalReader(f), relaxed_repo, BacktestingPy())
    strict_result = strict_repo.stage.call_args.args[2]
    result = relaxed_repo.stage.call_args.args[2]
    for field in ("orders", "fills", "trades", "equity", "final"):
        assert getattr(result, field) == getattr(strict_result, field)
    assert result.final["final_equity"] == D(1020) and result.final["realised_pnl"] == D(20)
    assert [e["equity"] for e in result.equity] == [D(1000), D(1010), D(1020)]
    assert CORE | {"UNKNOWN_ACTION_COVERAGE", "REPORTED_CORPORATE_ACTIONS", "RETROSPECTIVE_ADJUSTMENT"} <= set(result.warnings)
    assert relaxed_repo.stage.call_args.args[3] == basis


def test_split_shaped_input_retains_quantity_and_unrealised_arithmetic_loss():
    f = PublishedFixture()
    make_basis(f, "vendor_reported_unverified", action_coverage="unknown", warnings=["REPORTED_CORPORATE_ACTIONS"])
    f.action(DAYS[-1], "split")
    for b in f.tables["market_read.daily_ohlcv_v1"]:
        price = D(50) if b["session_date"] == DAYS[-1] else D(100)
        b.update(open=price, high=price, low=price, close=price)
    f.signals(1, exit_signal=False)
    repo = Mock()
    p = payload(execution=dict(initial_cash="2000", quantity=10, research_mode="price_series", use_exit_signal=True))
    simulate(UUID(int=124), p, MarketSignalReader(f), repo, BacktestingPy())
    result = repo.stage.call_args.args[2]
    assert [(x["side"], x["quantity"], x["price"]) for x in result.fills] == [("buy", 10, D(100))]
    assert not result.trades and result.final["open_quantity"] == 10
    assert result.final["realised_pnl"] == D(0) and result.final["unrealised_pnl"] == D(-500)
    assert [x["quantity"] for x in result.equity] == [0, 10, 10]
    assert [x["equity"] for x in result.equity] == [D(2000), D(2000), D(1500)]
    assert result.equity[-1]["cash"] == D(1000)
    assert CORE <= set(result.warnings)


@pytest.mark.parametrize("gap,net", [("11.5", D(15)), ("9", D(-10))])
def test_target_is_unchanged_in_price_series(gap, net):
    result = execute([(10, 10), (10, 12), (gap, gap)], [True, True, False], [False]*3, research_mode="price_series")
    assert result.orders[1]["reason"] == "target"
    assert result.fills[-1]["price"] == D(gap) and result.trades[0]["net_pnl"] == net
    assert result.final["final_equity"] == D(1000) + net


def test_last_bar_exit_remains_unfilled_in_price_series():
    result = execute([(10, 10), (10, 11), (11, 12)], [True, True, False], [False]*3, research_mode="price_series")
    assert result.orders[-1]["status"] == "unfilled_end" and result.orders[-1]["target_session"] is None
    assert len(result.fills) == 1 and not result.trades
    assert result.final["open_quantity"] == 10 and result.final["unrealised_pnl"] == 20


def test_last_bar_entry_remains_unfilled_in_price_series():
    result = execute([(10, 10), (11, 11), (12, 12)], [False, False, True], [False]*3, research_mode="price_series")
    assert result.orders[-1]["status"] == "unfilled_end" and not result.fills and not result.trades
    assert result.final["final_equity"] == 1000
