"""Approved live Yahoo smoke and screening acceptance on a disposable stack."""

from __future__ import annotations

import json
import os
from uuid import uuid4

import httpx
import psycopg
from psycopg.rows import dict_row

from coordinator.adapters import HTTP, Postgres
from coordinator.engine import Engine, validate


START = "2024-07-01"
END = "2024-08-12"  # exactly 30 completed XNYS sessions
SMOKE = ["BA", "BRK-B", "UBER"]
SCREEN = [
    "BA",
    "BRK-B",
    "CPNG",
    "CVNA",
    "NET",
    "RBLX",
    "PATH",
    "SNAP",
    "SNOW",
    "SPOT",
    "TWLO",
    "UBER",
]
URLS = {
    "market": "http://127.0.0.1:8001",
    "signal": "http://127.0.0.1:8002",
    "backtest": "http://127.0.0.1:8003",
    "evaluation": "http://127.0.0.1:8004",
}


def emit(event: str, **values) -> None:
    print(json.dumps({"event": event, **values}, default=str, sort_keys=True), flush=True)


def create(store: Postgres, config: dict) -> str:
    return store.create(validate(config))


def coverage(admin, revision: int, tickers: list[str]) -> list[dict]:
    rows = admin.execute(
        """SELECT i.ticker,c.instrument_id,c.start_date,c.end_date,
                  c.expected_count,c.present_count,c.missing_count,
                  c.action_coverage,c.price_basis,c.source,c.calendar_status,c.warnings,
                  (SELECT count(*) FROM market_read.daily_ohlcv_v1 b
                   WHERE b.instrument_id=c.instrument_id
                     AND b.session_date BETWEEN c.start_date AND c.end_date
                     AND b.valid_from_rev<=c.revision
                     AND (b.valid_to_rev IS NULL OR c.revision<b.valid_to_rev)) AS bars
           FROM market_read.coverage_v1 c
           JOIN market_read.instruments_v1 i USING(instrument_id)
           WHERE c.revision=%s AND i.ticker=ANY(%s)
             AND i.valid_from_rev<=%s
             AND (i.valid_to_rev IS NULL OR %s<i.valid_to_rev)
           ORDER BY i.ticker""",
        (revision, tickers, revision, revision),
    ).fetchall()
    result = [dict(row) for row in rows]
    assert [row["ticker"] for row in result] == sorted(tickers)
    for row in result:
        assert row["start_date"].isoformat() == START
        assert row["end_date"].isoformat() == END
        assert row["expected_count"] == row["present_count"] == row["bars"] == 30
        assert row["missing_count"] == 0
        assert row["action_coverage"] == "unknown"
        assert row["price_basis"] == "vendor_reported_unverified"
        assert row["source"] == "yahoo"
        assert row["calendar_status"] == "verified"
        assert "UNKNOWN_ACTION_COVERAGE" in row["warnings"]
    return result


def strategy() -> dict:
    close = {"field": "close"}
    sma = {"call": "sma", "args": [close, {"literal": 20}]}
    rsi = {"call": "rsi", "args": [close, {"literal": 14}]}
    return {
        "name": "v03-yahoo-live-explorer2",
        "semantics_version": "explorer-2",
        "entry": {
            "call": "and",
            "args": [
                {"call": "gt", "args": [close, sma]},
                {"call": "gt", "args": [rsi, {"literal": 50}]},
            ],
        },
        "exit": None,
        "outputs": {"sma20": sma, "rsi14": rsi},
    }


def main() -> None:
    research_dsn = os.getenv("RESEARCH_TEST_DSN")
    admin_dsn = os.getenv("QA_ADMIN_DSN")
    if not research_dsn or not admin_dsn:
        raise SystemExit("RESEARCH_TEST_DSN and QA_ADMIN_DSN are required")

    with httpx.Client(timeout=15, trust_env=False) as probe:
        market_caps = probe.get(URLS["market"] + "/v1/capabilities").json()
        signal_version = probe.get(URLS["signal"] + "/v1/version").json()
    assert "yahoo" in market_caps["providers"]
    assert market_caps["provider_limits"]["yahoo"] == {
        "exchange": "XNYS",
        "basis": "vendor_reported_unverified",
        "action_policy": "refuse",
        "identity": "provisional",
    }
    assert signal_version["backend"]["wrapper"] == "0.6.8"
    emit(
        "capabilities",
        market_yahoo=market_caps["provider_limits"]["yahoo"],
        talib=signal_version["backend"],
    )

    store = Postgres(research_dsn)
    client = HTTP(URLS, seconds=1800)
    try:
        smoke_id = create(
            store,
            {
                "mode": "refresh",
                "submission_id": str(uuid4()),
                "refresh": {
                    "provider": "yahoo",
                    "tickers": SMOKE,
                    "start_date": START,
                    "end_date": END,
                    "mode": "backfill",
                },
            },
        )
        smoke = Engine(store, client).run(smoke_id)
        assert smoke["state"] == "complete", smoke
        revision = smoke["resolved"]["market_revision"]
        assert revision == 1
        with psycopg.connect(admin_dsn, autocommit=True, row_factory=dict_row) as admin:
            smoke_coverage = coverage(admin, revision, SMOKE)
            ingest = admin.execute(
                """SELECT status,summary,error FROM market_private.jobs
                   WHERE run_id=%s""",
                (smoke["steps"]["ingest"]["run_id"],),
            ).fetchone()
        assert ingest["status"] == "succeeded" and ingest["error"] is None
        assert ingest["summary"]["accepted"] == 90
        emit(
            "yahoo_smoke_passed",
            experiment_id=smoke_id,
            market_revision=revision,
            tickers=SMOKE,
            sessions=30,
            accepted_bars=ingest["summary"]["accepted"],
            publication_warnings=smoke["steps"]["publish"]["warnings"],
            coverage=smoke_coverage,
        )

        register_id = create(
            store,
            {
                "mode": "register",
                "submission_id": str(uuid4()),
                "strategy": strategy(),
            },
        )
        registered = Engine(store, client).run(register_id)
        assert registered["state"] == "complete", registered
        strategy_version = registered["steps"]["register"]["result_ids"][
            "strategy_version_id"
        ]

        screen_id = create(
            store,
            {
                "mode": "batch_screen",
                "submission_id": str(uuid4()),
                "tickers": SCREEN,
                "as_of": END,
                "refresh": {
                    "provider": "yahoo",
                    "tickers": SCREEN,
                    "start_date": START,
                    "end_date": END,
                    "mode": "refresh",
                },
                "strategy_version_ids": [strategy_version],
                "diagnostics": True,
                "evaluate_screening": True,
                "continue_on_independent_failure": True,
            },
        )
        screened = Engine(store, client).run(screen_id)
        assert screened["state"] == "complete", screened
        screen_revision = screened["resolved"]["market_revision"]
        assert screen_revision == 2
        signal_step = screened["steps"]["explorer/0/signals"]
        screening_step = screened["steps"]["explorer/0/screen"]
        evaluation_step = screened["steps"]["explorer/0/A"]
        assert signal_step["summary"]["rows"] == len(SCREEN)
        assert signal_step["summary"]["available"] == len(SCREEN)
        assert screening_step["summary"]["requested"] == len(SCREEN)
        assert screening_step["summary"]["available"] == len(SCREEN)
        assert evaluation_step["summary"]["pack"] == "A"
        with psycopg.connect(admin_dsn, autocommit=True, row_factory=dict_row) as admin:
            screen_coverage = coverage(admin, screen_revision, SCREEN)
            condition_count = admin.execute(
                """SELECT count(*) AS count FROM signal_private.condition_rows
                   WHERE signal_run_id=%s""",
                (signal_step["result_ids"]["signal_run_id"],),
            ).fetchone()["count"]
        assert condition_count > len(SCREEN)
        emit(
            "yahoo_screening_passed",
            experiment_id=screen_id,
            market_revision=screen_revision,
            tickers=SCREEN,
            sessions=30,
            strategy_version_id=strategy_version,
            signal_run_id=signal_step["result_ids"]["signal_run_id"],
            screening_run_id=screening_step["result_ids"]["screening_run_id"],
            evaluation_run_id=evaluation_step["result_ids"]["evaluation_run_id"],
            signal_summary=signal_step["summary"],
            screening_summary=screening_step["summary"],
            condition_rows=condition_count,
            coverage=screen_coverage,
        )
    finally:
        client.http.close()
        store.db.close()


if __name__ == "__main__":
    main()
