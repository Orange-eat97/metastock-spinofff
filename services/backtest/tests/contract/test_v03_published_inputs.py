"""Producer-shaped row fixtures; tests adapter SQL parameters, not PostgreSQL itself."""
from copy import deepcopy
from datetime import date
from decimal import Decimal as D
import re
from uuid import UUID

import pytest

from backtest.adapters.market_signal_sql import MarketSignalReader
from backtest.domain.execution import Fault, Payload

DAYS = [date(2024, 7, n) for n in (1, 2, 3)]
BEFORE, AFTER = date(2024, 6, 28), date(2024, 7, 5)
RUN1, RUN2 = UUID(int=100), UUID(int=101)


class Rows(list):
    def fetchone(self):
        assert len(self) <= 1
        return self[0] if self else None


class PublishedFixture:
    """Only public view names and explicit projections are accepted.

    Simulates interval membership and date/range filtering *after* checking the
    actual consumer predicates. A separate live test must verify actual SQL.
    """
    def __init__(self, semantics="explorer-2"):
        self.calls = []
        self.tables = {
            "signal_read.signal_runs_v1": [
                dict(signal_run_id=run, strategy_version_id=UUID(int=40), market_revision=rev,
                     universe=[1], start_date=DAYS[0], end_date=DAYS[-1], implementation_version="fixture",
                     semantics_version=semantics, config_hash=f"fixture-{rev}", input_basis={"1": "raw_verified"},
                     initialisation={}, warnings=[])
                for run, rev in ((RUN1, 1), (RUN2, 2))],
            "market_read.published_datasets_v1": [dict(revision=r, manifest_hash=f"market-{r}",
                quality_status="clean", provenance={"source": "fixture"}) for r in (1, 2)],
            "market_read.instruments_v1": [dict(instrument_id=1, exchange="XNYS", currency="USD",
                instrument_type="equity", listed_on=BEFORE, delisted_on=None, valid_from_rev=1, valid_to_rev=None)],
            "market_read.coverage_v1": [dict(revision=r, instrument_id=1, start_date=DAYS[0], end_date=DAYS[-1],
                expected_count=3, present_count=3, missing_count=0, action_coverage="verified",
                action_coverage_start=DAYS[0], action_coverage_end=DAYS[-1], price_basis="raw_verified",
                source="fixture", calendar_status="verified", warnings=[]) for r in (1, 2)],
            "market_read.sessions_v1": [dict(exchange="XNYS", session_date=d, valid_from_rev=1, valid_to_rev=None)
                for d in (BEFORE, *DAYS, AFTER)],
            "market_read.daily_ohlcv_v1": [self.bar(d, o, c, valid_to_rev=2 if d == DAYS[1] else None)
                for d, o, c in zip(DAYS, (10, 11, 13), (10, 12, 13))] + [self.bar(DAYS[1], 11, 11, valid_from_rev=2)],
            "market_read.corporate_actions_v1": [],
            "signal_read.signals_v1": [dict(signal_run_id=run, instrument_id=1, session_date=d,
                entry_signal=e, exit_signal=x, data_status="valid", reason=None, outputs={})
                for run in (RUN1, RUN2) for d, e, x in zip(DAYS, (True, False, False), (False, True, False))],
        }

    @staticmethod
    def bar(d, o, c, **kw):
        return dict(dict(instrument_id=1, session_date=d, open=D(o), high=max(D(o), D(c)),
            low=min(D(o), D(c)), close=D(c), volume=100, source="fixture", price_basis="raw_verified",
            valid_from_rev=1, valid_to_rev=None), **kw)

    def execute(self, sql, args):
        sql = " ".join(sql.split())
        self.calls.append((sql, deepcopy(args)))
        m = re.fullmatch(r"SELECT (.+?) FROM ([\w.]+) WHERE (.+)", sql)
        assert m, sql
        projection, table, where = m.groups()
        assert table in self.tables and "*" not in projection
        rows = self.tables[table]
        if table == "signal_read.signal_runs_v1":
            assert where == "signal_run_id=%s"
            rows = [r for r in rows if r["signal_run_id"] == args[0]]
        elif table == "market_read.published_datasets_v1":
            assert where == "revision=%s"
            rows = [r for r in rows if r["revision"] == args[0]]
        else:
            if table == "market_read.sessions_v1":
                assert "exchange=ANY(%(exchanges)s)" in where
                rows = [r for r in rows if r["exchange"] in args["exchanges"]]
            else:
                assert "instrument_id=ANY(%(ids)s)" in where
                rows = [r for r in rows if r["instrument_id"] in args["ids"]]
            if table == "market_read.coverage_v1":
                assert "revision=%(rev)s" in where
                rows = [r for r in rows if r["revision"] == args["rev"]]
            elif table == "signal_read.signals_v1":
                assert "signal_run_id=%(signal)s" in where
                rows = [r for r in rows if r["signal_run_id"] == args["signal"]]
            else:
                assert "valid_from_rev <= %(rev)s AND (valid_to_rev IS NULL OR %(rev)s < valid_to_rev)" in where
                rows = [r for r in rows if r["valid_from_rev"] <= args["rev"] and
                        (r["valid_to_rev"] is None or args["rev"] < r["valid_to_rev"])]
            if table not in ("market_read.coverage_v1", "market_read.instruments_v1"):
                field = "ex_date" if table == "market_read.corporate_actions_v1" else "session_date"
                assert f"{field} BETWEEN %(start)s AND %(end)s" in where
                rows = [r for r in rows if args["start"] <= r[field] <= args["end"]]
            if "ORDER BY" in where:
                order = where.split("ORDER BY ")[1].split(",")
                rows = sorted(rows, key=lambda r: tuple(r[k.strip()] for k in order))
        return Rows([{k: deepcopy(r[k]) for k in (part.strip() for part in projection.split(","))} for r in rows])

    def coverage(self, **changes):
        self.tables["market_read.coverage_v1"][0].update(changes)

    def signals(self, index, **changes):
        self.tables["signal_read.signals_v1"][index].update(changes)

    def action(self, d, kind="split"):
        self.tables["market_read.corporate_actions_v1"].append(dict(instrument_id=1, action_type=kind,
            ex_date=d, valid_from_rev=1, valid_to_rev=None))


def payload(run=RUN1, revision=1, **kw):
    return Payload(**dict(dict(signal_run_id=run, market_revision=revision, start_date=DAYS[0],
        end_date=DAYS[-1]), **kw))


def read(fixture, p=None):
    p = p or payload()
    reader = MarketSignalReader(fixture)
    manifest = reader.admit(p)
    return manifest, list(reader.batches(p, manifest))[0]


@pytest.mark.parametrize("semantics", ["explorer-1", "explorer-2"])
def test_version_agnostic_nullable_signals(semantics):
    fixture = PublishedFixture(semantics)
    fixture.signals(2, entry_signal=None, exit_signal=None, data_status="unavailable", reason="warmup")
    m, (instrument, data, error) = read(fixture)
    assert m["signal"]["semantics_version"] == semantics
    assert m["signal"]["market_revision"] == 1 and m["market"]["revision"] == 1
    assert instrument == 1 and error is None
    bars, entries, exits, warnings, basis = data
    assert [b.session for b in bars] == DAYS
    assert entries == [True, False, None] and exits == [False, True, None]
    assert warnings == [] and basis == "raw_verified"


@pytest.mark.parametrize("semantics", ["explorer-1", "explorer-2"])
@pytest.mark.parametrize("reason", ["warmup", "undefined_expression"])
@pytest.mark.parametrize("known_exit", [True, False])
def test_unavailable_entry_does_not_erase_independent_exit(semantics, reason, known_exit):
    fixture = PublishedFixture(semantics)
    fixture.signals(1, entry_signal=None, exit_signal=known_exit, data_status="unavailable", reason=reason)
    _, (_, data, error) = read(fixture)
    assert error is None
    assert data[1] == [True, None, False] and data[2] == [False, known_exit, False]


@pytest.mark.parametrize("changes", [dict(entry_signal=True, exit_signal=None, reason="warmup"),
    dict(entry_signal=None, exit_signal=True, reason="missing_bar"),
    dict(entry_signal=None, exit_signal=True, reason="unknown_reason")])
def test_inconsistent_nonvalid_signal_rejected(changes):
    fixture = PublishedFixture()
    fixture.signals(1, data_status="unavailable", **changes)
    _, (_, data, error) = read(fixture)
    assert data is None and error.code == "INVALID_SIGNAL_STATUS"


def test_valid_entry_independent_unknown_exit():
    fixture = PublishedFixture()
    fixture.signals(1, entry_signal=False, exit_signal=None)
    _, (_, data, error) = read(fixture)
    assert error is None and data[1][1] is False and data[2][1] is None


def test_pinned_revision_and_corrected_history():
    fixture = PublishedFixture()
    # Start with only the original revision published; append correction later.
    datasets = fixture.tables["market_read.published_datasets_v1"]
    new = datasets.pop()
    before = read(fixture)
    datasets.append(new)
    after = read(fixture)
    assert before == after
    _, (_, old_data, _) = after
    m, (_, new_data, error) = read(fixture, payload(RUN2, 2))
    assert error is None and m["market"]["revision"] == 2
    assert old_data[0][1].close == D(12) and new_data[0][1].close == D(11)
    assert old_data[0][0] == new_data[0][0]


@pytest.mark.parametrize("p,code", [(payload(revision=2), "REVISION_MISMATCH"),
    (payload(start_date=BEFORE), "DATE_RANGE_MISMATCH"), (payload(end_date=AFTER), "DATE_RANGE_MISMATCH")])
def test_admission_rejects_wrong_pin_or_range(p, code):
    fixture = PublishedFixture()
    with pytest.raises(Fault) as exc:
        MarketSignalReader(fixture).admit(p)
    assert exc.value.code == code and len(fixture.calls) == 1


def test_missing_revision_does_not_fallback():
    fixture = PublishedFixture()
    fixture.tables["market_read.published_datasets_v1"].pop(0)
    with pytest.raises(Fault) as exc:
        MarketSignalReader(fixture).admit(payload())
    assert exc.value.code == "MARKET_REVISION_NOT_FOUND"


def test_subrange_excludes_other_sessions_and_signals():
    _, (_, data, error) = read(PublishedFixture(), payload(start_date=DAYS[1], end_date=DAYS[1]))
    assert error is None and [b.session for b in data[0]] == [DAYS[1]]
    assert data[1:3] == ([False], [True])


@pytest.mark.parametrize("kind", ["split", "dividend"])
@pytest.mark.parametrize("day", DAYS)
def test_actions_inclusive_interval_rejected(kind, day):
    fixture = PublishedFixture()
    fixture.action(day, kind)
    _, (_, data, error) = read(fixture)
    assert data is None and error.code == "CORPORATE_ACTION"


def test_actions_outside_interval_with_verified_coverage_allowed():
    fixture = PublishedFixture()
    fixture.action(BEFORE)
    fixture.action(AFTER, "dividend")
    _, (_, data, error) = read(fixture)
    assert error is None and data is not None


@pytest.mark.parametrize("coverage", [dict(action_coverage="unknown"), dict(action_coverage_start=None),
    dict(action_coverage_end=None), dict(action_coverage_start=DAYS[1]), dict(action_coverage_end=DAYS[1])])
def test_complete_bars_and_empty_action_list_do_not_prove_coverage(coverage):
    fixture = PublishedFixture()
    fixture.coverage(**coverage)
    _, (_, data, error) = read(fixture)
    assert data is None and error.code == "ACTION_COVERAGE_UNKNOWN"


@pytest.mark.parametrize("basis", ["vendor_reported_unverified", "vendor_total_return_adjusted", "new_provider_basis"])
def test_unapproved_basis_fails_closed(basis):
    fixture = PublishedFixture()
    fixture.coverage(price_basis=basis)
    _, (_, data, error) = read(fixture)
    assert data is None and error.code == "UNSUPPORTED_PRICE_BASIS"


def test_verified_split_adjusted_requires_retrospective_warnings():
    fixture = PublishedFixture()
    fixture.coverage(price_basis="vendor_split_adjusted", source="vendor", warnings=["PROVIDER_WARNING"])
    for bar in fixture.tables["market_read.daily_ohlcv_v1"]:
        bar.update(price_basis="vendor_split_adjusted", source="vendor")
    _, (_, data, error) = read(fixture)
    assert error is None and data[3] == ["PROVIDER_WARNING", "FICTITIOUS_VENDOR_PRICE_UNITS", "RETROSPECTIVE_ADJUSTMENT"]
    assert data[4] == "vendor_split_adjusted"
    fixture.coverage(action_coverage="unknown")
    _, (_, data, error) = read(fixture)
    assert data is None and error.code == "ACTION_COVERAGE_UNKNOWN"


@pytest.mark.parametrize("mutation,code", [("gap", "MISSING_SESSION"), ("zero", "ZERO_VOLUME_UNSUPPORTED"),
    ("mixed_basis", "MIXED_BASIS"), ("mixed_source", "MIXED_BASIS"), ("missing_signal", "SIGNAL_GRID_MISMATCH")])
def test_data_grid_and_coherence(mutation, code):
    fixture = PublishedFixture()
    bars = fixture.tables["market_read.daily_ohlcv_v1"]
    if mutation == "gap":
        bars.pop(1)
    elif mutation == "zero":
        bars[1]["volume"] = 0
    elif mutation == "mixed_basis":
        bars[1]["price_basis"] = "vendor_split_adjusted"
    elif mutation == "mixed_source":
        bars[1]["source"] = "other"
    else:
        fixture.tables["signal_read.signals_v1"].pop(1)
    _, (_, data, error) = read(fixture)
    assert data is None and error.code == code
