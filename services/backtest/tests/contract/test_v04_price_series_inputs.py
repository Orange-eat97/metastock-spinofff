"""Use the unchanged v0.3 producer-shaped fixture and actual S3 SQL reader."""
from decimal import Decimal as D
from uuid import UUID
from unittest.mock import Mock

import pytest

from backtest.application.simulate import simulate
from backtest.domain.events import Result
from backtest.domain.execution import Fault, Payload
from backtest.adapters.market_signal_sql import MarketSignalReader
from test_v03_published_inputs import PublishedFixture, DAYS, BEFORE, AFTER, RUN1, RUN2, payload, read

CORE = {"PRICE_SERIES_HYPOTHETICAL", "CORPORATE_ACTION_ACCOUNTING_NOT_MODELED"}


def opt_in(**kw):
    return payload(execution={"research_mode": "price_series", "use_exit_signal": True}, **kw)


def make_basis(f, basis, source="yahoo", **coverage):
    f.coverage(price_basis=basis, source=source, **coverage)
    for b in f.tables["market_read.daily_ohlcv_v1"]:
        b.update(price_basis=basis, source=source)


@pytest.mark.parametrize("basis", ["raw_verified", "vendor_split_adjusted", "vendor_reported_unverified", "vendor_total_return_adjusted"])
@pytest.mark.parametrize("kind", ["split", "dividend", None])
def test_opt_in_uses_exact_prices_and_records_provenance(basis, kind):
    f = PublishedFixture()
    make_basis(f, basis, action_coverage="unknown", action_coverage_start=None, action_coverage_end=None,
               warnings=["RETROSPECTIVE", "PROVISIONAL_TICKER_IDENTITY"])
    if kind:
        f.action(DAYS[1], kind)
    _, (_, data, error) = read(f)
    assert data is None and error.code == "ACTION_COVERAGE_UNKNOWN"
    m, (_, data, error) = read(f, opt_in())
    assert error is None
    bars, entries, exits, warnings, actual_basis = data
    assert [(b.open, b.close) for b in bars] == [(D(10), D(10)), (D(11), D(12)), (D(13), D(13))]
    assert entries == [True, False, False] and exits == [False, True, False]
    assert actual_basis == basis
    assert CORE | {"UNKNOWN_ACTION_COVERAGE", "RETROSPECTIVE", "RETROSPECTIVE_ADJUSTMENT", "PROVISIONAL_TICKER_IDENTITY"} <= set(warnings)
    assert ("REPORTED_CORPORATE_ACTIONS" in warnings) == bool(kind)
    assert m["research_mode"] == "price_series"
    evidence = m["instrument_inputs"]["1"]
    assert evidence["price_basis"] == basis and evidence["source"] == "yahoo"
    assert evidence["action_coverage"] == "unknown" and evidence["action_coverage_start"] is None
    assert evidence["action_count"] == int(bool(kind))
    assert evidence["warnings"] == warnings
    assert m["market"]["revision"] == m["signal"]["market_revision"] == 1


@pytest.mark.parametrize("basis", ["vendor_split_adjusted", "vendor_total_return_adjusted"])
def test_declared_adjusted_basis_retrospective_without_producer_warning(basis):
    f = PublishedFixture()
    make_basis(f, basis)
    _, (_, data, error) = read(f, opt_in())
    assert error is None
    assert "RETROSPECTIVE_ADJUSTMENT" in data[3]
    assert "UNKNOWN_ACTION_COVERAGE" not in data[3]


def test_known_action_with_verified_coverage_strict_refuses_relaxed_accepts():
    f = PublishedFixture()
    f.action(DAYS[1], "split")
    assert read(f)[1][2].code == "CORPORATE_ACTION"
    _, (_, data, error) = read(f, opt_in())
    assert error is None and "REPORTED_CORPORATE_ACTIONS" in data[3]
    assert "UNKNOWN_ACTION_COVERAGE" not in data[3]


def test_producer_report_only_not_misrepresented_as_action_rows():
    f = PublishedFixture()
    make_basis(f, "vendor_reported_unverified", action_coverage="unknown",
               warnings=["REPORTED_CORPORATE_ACTIONS", "UNKNOWN_ACTION_COVERAGE", "RETROSPECTIVE"])
    m, (_, data, error) = read(f, opt_in())
    assert error is None and data[3].count("REPORTED_CORPORATE_ACTIONS") == 1
    assert data[3].count("UNKNOWN_ACTION_COVERAGE") == 1
    assert m["instrument_inputs"]["1"]["action_count"] == 0  # count only published rows, not proof of absence


@pytest.mark.parametrize("mutation,code", [
    ("gap", "MISSING_SESSION"), ("zero", "ZERO_VOLUME_UNSUPPORTED"),
    ("mixed_basis", "MIXED_BASIS"), ("mixed_source", "MIXED_BASIS"),
    ("bad_price", "INVALID_BAR"), ("nan", "INVALID_BAR"), ("bad_range", "INVALID_BAR"),
    ("bad_volume", "INVALID_BAR"), ("calendar", "CALENDAR_UNVERIFIED"),
    ("arbitrary_basis", "UNSUPPORTED_PRICE_BASIS"), ("missing_signal", "SIGNAL_GRID_MISMATCH"),
    ("invalid_signal", "INVALID_SIGNAL_STATUS"), ("currency", "UNSUPPORTED_INSTRUMENT"),
    ("instrument_type", "UNSUPPORTED_INSTRUMENT"), ("exchange", "UNSUPPORTED_EXCHANGE"),
    ("missing_metadata", "MISSING_METADATA"),
])
def test_integrity_guards_remain_fail_closed(mutation, code):
    f = PublishedFixture()
    make_basis(f, "vendor_reported_unverified", action_coverage="unknown")
    f.action(DAYS[1], "split")
    bars = f.tables["market_read.daily_ohlcv_v1"]
    if mutation == "gap": bars.pop(1)
    elif mutation == "zero": bars[1]["volume"] = 0
    elif mutation == "mixed_basis": bars[1]["price_basis"] = "raw_verified"
    elif mutation == "mixed_source": bars[1]["source"] = "other"
    elif mutation == "bad_price": bars[1]["open"] = D(0)
    elif mutation == "nan": bars[1]["high"] = D("NaN")
    elif mutation == "bad_range": bars[1]["high"] = D(1)
    elif mutation == "bad_volume": bars[1]["volume"] = -1
    elif mutation == "calendar": f.coverage(calendar_status="unknown")
    elif mutation == "arbitrary_basis": make_basis(f, "invented_basis", action_coverage="unknown")
    elif mutation == "missing_signal": f.tables["signal_read.signals_v1"].pop(1)
    elif mutation == "invalid_signal": f.signals(1, entry_signal=None, exit_signal=True, data_status="unavailable", reason="missing_bar")
    elif mutation == "currency": f.tables["market_read.instruments_v1"][0]["currency"] = "SGD"
    elif mutation == "instrument_type": f.tables["market_read.instruments_v1"][0]["instrument_type"] = "option"
    elif mutation == "exchange": f.tables["market_read.instruments_v1"][0]["exchange"] = "XSES"
    else: f.tables["market_read.coverage_v1"].pop(0)
    m, (_, data, error) = read(f, opt_in())
    assert data is None and error.code == code
    assert m["instrument_inputs"]["1"]["reason"] == code


@pytest.mark.parametrize("semantics", ["explorer-1", "explorer-2"])
@pytest.mark.parametrize("reason", ["warmup", "undefined_expression"])
def test_nullable_entry_known_exit_preserved(semantics, reason):
    f = PublishedFixture(semantics)
    f.signals(1, entry_signal=None, exit_signal=True, data_status="unavailable", reason=reason)
    _, (_, data, error) = read(f, opt_in())
    assert error is None and data[1:3] == ([True, None, False], [False, True, False])


@pytest.mark.parametrize("kwargs,code", [({"revision": 2}, "REVISION_MISMATCH"), ({"start_date": BEFORE}, "DATE_RANGE_MISMATCH"), ({"end_date": AFTER}, "DATE_RANGE_MISMATCH")])
def test_relaxed_admission_still_pinned(kwargs, code):
    with pytest.raises(Fault) as exc:
        MarketSignalReader(PublishedFixture()).admit(opt_in(**kwargs))
    assert exc.value.code == code


def test_policy_replayed_on_persisted_payload_and_historical_revision():
    from backtest.domain.execution import canonical
    f = PublishedFixture()
    d = f.tables["market_read.published_datasets_v1"]
    second = d.pop()
    p = opt_in()
    original = read(f, p)
    d.append(second)
    restored = Payload.model_validate(canonical(p))
    assert read(f, restored) == original
    assert read(f, opt_in(run=RUN2, revision=2))[1][1][0][1].close == D(11)


def test_relaxed_all_unavailable_never_publishes_or_simulates():
    f = PublishedFixture()
    f.tables["market_read.daily_ohlcv_v1"].pop(1)
    repo, simulator = Mock(), Mock()
    with pytest.raises(Fault) as exc:
        simulate(UUID(int=77), opt_in(), MarketSignalReader(f), repo, simulator)
    assert exc.value.code == "ALL_INSTRUMENTS_UNAVAILABLE"
    simulator.run.assert_not_called()
    repo.publish.assert_not_called()
    assert repo.unavailable.call_args.kwargs["warnings"] and repo.unavailable.call_args.kwargs["basis"] == "raw_verified"


@pytest.mark.parametrize("bounds", [dict(action_coverage_start=None), dict(action_coverage_end=None),
    dict(action_coverage_start=DAYS[1]), dict(action_coverage_end=DAYS[1])])
def test_verified_but_incomplete_action_range_retains_unknown_warning(bounds):
    f = PublishedFixture()
    f.coverage(**bounds)
    assert read(f)[1][2].code == "ACTION_COVERAGE_UNKNOWN"
    m, (_, data, error) = read(f, opt_in())
    assert error is None and "UNKNOWN_ACTION_COVERAGE" in data[3]
    assert m["instrument_inputs"]["1"]["action_coverage"] == "verified"  # unchanged producer value, not a new certification


def test_partial_universe_records_unavailable_warnings_without_equity():
    from copy import deepcopy
    f = PublishedFixture()
    # Same revision and sessions; second instrument has a missing bar.
    for table in ("market_read.instruments_v1", "market_read.coverage_v1", "market_read.daily_ohlcv_v1", "signal_read.signals_v1"):
        rows = f.tables[table]
        copies = [dict(deepcopy(row), instrument_id=2) for row in rows]
        if table.endswith("daily_ohlcv_v1"):
            copies = [r for r in copies if r["session_date"] != DAYS[1]]
        if table.endswith("coverage_v1"):
            for r in copies:
                r["action_coverage"] = "unknown"
                r["warnings"] = ["PROVIDER_WARNING"]
        rows.extend(copies)
    for s in f.tables["signal_read.signal_runs_v1"]:
        s["universe"] = [1, 2]
    repo, simulator = Mock(), Mock()
    simulator.run.return_value = Result()
    run = UUID(int=78)
    p = opt_in()
    simulate(run, p, MarketSignalReader(f), repo, simulator)
    assert simulator.run.call_count == 1 and repo.stage.call_count == 1
    assert repo.stage.call_args.args[1] == 1
    assert repo.unavailable.call_args.args == (run, 2, "MISSING_SESSION", p.execution.initial_cash)
    assert "PROVIDER_WARNING" in repo.unavailable.call_args.kwargs["warnings"]
    _, _, m, summary = repo.publish.call_args.args
    assert summary == dict(succeeded=1, unavailable=1, unavailable_reasons={"MISSING_SESSION": 1}, partial=True)
    assert m["instrument_inputs"]["2"]["reason"] == "MISSING_SESSION"
