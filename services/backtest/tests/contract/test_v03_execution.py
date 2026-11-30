"""Exact event oracles against the actual pinned library, not a replacement engine."""
from datetime import date
from decimal import Decimal as D
from uuid import UUID, uuid5

import pytest

from backtest.adapters.backtesting_py import BacktestingPy
from backtest.domain.events import Bar
from backtest.domain.execution import Execution

DAYS = [date(2024, 7, n) for n in (1, 2, 3)]
RUN = UUID(int=123)
INSTRUMENT = 7


def execute(prices, entries, exits, **config):
    bars = [Bar(day, D(o), max(D(o), D(c)), min(D(o), D(c)), D(c), 100)
            for day, (o, c) in zip(DAYS, prices, strict=False)]
    return BacktestingPy().run(bars, entries, exits, Execution(initial_cash="1000", quantity=10, **config), RUN, INSTRUMENT)


def ident(kind, sequence):
    return uuid5(RUN, f"{INSTRUMENT}:{kind}:{sequence}")


def ledger(result):
    return [(e["session_date"], e["cash"], e["quantity"], e["mark_price"], e["market_value"], e["equity"])
            for e in result.equity]


def test_gold_exact_events_and_accounting():
    result = execute([(10, 10), (11, 12), (13, 13)], [True, False, False], [False, True, False], use_exit_signal=True)
    assert result.orders == [
        dict(order_id=ident("order", 0), decision_session=DAYS[0], side="buy", quantity=10,
             status="filled", reason="entry_signal", target_session=DAYS[1], triggers=["entry_signal"]),
        dict(order_id=ident("order", 1), decision_session=DAYS[1], side="sell", quantity=10,
             status="filled", reason="signal", target_session=DAYS[2], triggers=["signal"]),
    ]
    assert result.fills == [
        dict(fill_id=ident("fill", 0), order_id=ident("order", 0), fill_session=DAYS[1],
             side="buy", quantity=10, price=D(11), fee=D(0)),
        dict(fill_id=ident("fill", 1), order_id=ident("order", 1), fill_session=DAYS[2],
             side="sell", quantity=10, price=D(13), fee=D(0)),
    ]
    assert result.trades == [dict(trade_id=ident("trade", 0), entry_fill_id=ident("fill", 0),
        exit_fill_id=ident("fill", 1), entry_session=DAYS[1], exit_session=DAYS[2],
        net_pnl=D(20), holding_sessions=1, exit_reason="signal")]
    assert ledger(result) == [(DAYS[0], 1000, 0, 10, 0, 1000), (DAYS[1], 890, 10, 12, 120, 1010),
                              (DAYS[2], 1020, 0, 13, 0, 1020)]
    assert result.final == dict(status="succeeded", reason=None, initial_cash=D(1000), final_equity=D(1020),
                                open_quantity=0, realised_pnl=D(20), unrealised_pnl=D(0), trade_count=1)


@pytest.mark.parametrize("next_open,pnl", [("11.5", D(15)), ("9", D(-10))])
def test_target_is_close_trigger_not_guaranteed_profit(next_open, pnl):
    result = execute([(10, 10), (10, 12), (next_open, next_open)], [True, True, False], [False]*3)
    assert len(result.orders) == len(result.fills) == 2
    assert result.orders[1]["decision_session"] == DAYS[1]
    assert result.orders[1]["reason"] == "target"
    assert result.fills[1]["fill_session"] == DAYS[2] and result.fills[1]["price"] == D(next_open)
    assert result.equity[1]["equity"] == 1020
    assert result.trades[0]["net_pnl"] == pnl
    assert result.final["final_equity"] == D(1000) + pnl
    assert result.final["realised_pnl"] == pnl and result.final["unrealised_pnl"] == 0


def test_unknown_entry_known_exit_closes_existing_position():
    result = execute([(10, 10), (11, 12), (13, 13)], [True, None, False], [False, True, False], use_exit_signal=True)
    assert result.trades[0]["exit_reason"] == "signal"
    assert result.final["realised_pnl"] == 20
    assert result.warnings == [dict(code="UNKNOWN_SIGNALS", sessions=1)]


def test_unknown_exit_does_not_close_position():
    result = execute([(10, 10), (10, 11), (11, 11)], [True, False, False], [False, None, False], use_exit_signal=True)
    assert len(result.fills) == 1 and not result.trades
    assert result.final["open_quantity"] == 10 and result.final["unrealised_pnl"] == 10
    assert result.final["realised_pnl"] == 0


def test_last_bar_entry_has_no_fill():
    result = execute([(10, 10), (11, 11), (12, 12)], [False, False, True], [False]*3)
    assert result.orders == [dict(order_id=ident("order", 0), decision_session=DAYS[2], side="buy", quantity=10,
                                status="unfilled_end", reason="entry_signal", target_session=None, triggers=["entry_signal"])]
    assert not result.fills and not result.trades and result.final["final_equity"] == 1000


def test_last_bar_exit_stays_open_and_marked():
    result = execute([(10, 10), (10, 11), (11, 12)], [True, True, False], [False]*3)
    assert len(result.fills) == 1 and not result.trades
    assert result.orders[-1]["status"] == "unfilled_end" and result.orders[-1]["reason"] == "target"
    assert result.orders[-1]["target_session"] is None
    assert result.final["open_quantity"] == 10 and result.final["realised_pnl"] == 0
    assert result.final["unrealised_pnl"] == 20 and result.final["final_equity"] == 1020


def test_future_perturbation_preserves_completed_prefix_events():
    a = execute([(10, 10), (10, 12), (11, 11)], [True, False, False], [False]*3)
    b = execute([(10, 10), (10, 12), (8, 8)], [True, False, False], [False]*3)
    assert a.orders == b.orders  # same close decisions and next expected session
    assert a.fills[:1] == b.fills[:1]
    assert a.equity[:2] == b.equity[:2]
    assert a.trades[0]["net_pnl"] == 10 and b.trades[0]["net_pnl"] == -20
