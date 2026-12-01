"""Disposable full-stack screening benchmark for the v0.3 acceptance matrix.

The seed phase creates deterministic synthetic market publications through the
owner schema in a fresh disposable database. The run phase times the live
Coordinator -> S2 -> S4 Pack A path, including SQL reads, TA-Lib computation,
atomic publication, HTTP polling and orchestration. It never targets the normal
integrated volume and never contacts a market-data provider.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import time
from datetime import date, datetime, time as wall_time, timedelta, timezone
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb


def business_dates(end: date, count: int) -> list[date]:
    dates: list[date] = []
    cursor = end
    while len(dates) < count:
        if cursor.weekday() < 5:
            dates.append(cursor)
        cursor -= timedelta(days=1)
    return sorted(dates)


def seed(admin_dsn: str, end: date, symbols: int) -> dict:
    all_dates = business_dates(end, 756)
    one_year = all_dates[-252:]
    ingest_id = uuid4()
    quality_id = uuid4()
    now = datetime.now(timezone.utc)
    with psycopg.connect(admin_dsn) as conn:
        if conn.execute(
            "SELECT count(*) FROM market_private.dataset_revisions"
        ).fetchone()[0]:
            raise SystemExit("scale seed requires a fresh disposable database")
        with conn.transaction():
            conn.execute(
                """INSERT INTO market_private.jobs
                   (run_id,operation,idempotency_key,request_id,canonical_payload,
                    request_hash,status,started_at,finished_at,result_ids,summary)
                   VALUES (%s,'ingestions','scale-seed',%s,%s,'scale-seed',
                           'succeeded',%s,%s,%s,%s)""",
                (
                    ingest_id,
                    uuid4(),
                    Jsonb({"provider": "synthetic_scale", "symbols": symbols}),
                    now,
                    now,
                    Jsonb({"ingest_run_id": str(ingest_id)}),
                    Jsonb({"rows": symbols * len(all_dates)}),
                ),
            )
            conn.execute(
                "INSERT INTO market_private.quality_reports VALUES (%s,%s,%s)",
                (quality_id, ingest_id, Jsonb({"synthetic": True})),
            )
            conn.execute(
                """INSERT INTO market_private.ingest_runs
                   (run_id,quality_report_id,source,scopes,structural_errors)
                   VALUES (%s,%s,'synthetic_scale',%s,0)""",
                (ingest_id, quality_id, Jsonb({"symbols": symbols})),
            )
            conn.execute(
                """INSERT INTO market_private.dataset_revisions
                   (revision,parent_revision,manifest_hash,quality_status,coverage,provenance)
                   VALUES (1,NULL,'scale-1y','verified',%s,%s),
                          (2,1,'scale-3y','verified',%s,%s)""",
                (
                    Jsonb({"instruments": symbols, "sessions": 252}),
                    Jsonb({"fixture": "synthetic-scale-v1", "years": 1}),
                    Jsonb({"instruments": symbols, "sessions": 756}),
                    Jsonb({"fixture": "synthetic-scale-v1", "years": 3}),
                ),
            )
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO market_private.instruments(stable_key) VALUES (%s)",
                    [
                        (f"SCALE-{number:04d}",)
                        for number in range(1, symbols + 1)
                    ],
                )
            conn.execute(
                """INSERT INTO market_private.instrument_revisions
                   (instrument_id,ticker,exchange,currency,instrument_type,valid_from_rev)
                   SELECT instrument_id,
                          'SCALE' || lpad(instrument_id::text,4,'0'),
                          'XNYS','USD','equity',1
                   FROM market_private.instruments ORDER BY instrument_id"""
            )
            session_rows = []
            for session in all_dates:
                revision = 1 if session in one_year else 2
                opened = datetime.combine(
                    session, wall_time(14, 30), tzinfo=timezone.utc
                )
                session_rows.append(
                    ("XNYS", session, opened, opened + timedelta(hours=6, minutes=30), revision)
                )
            with conn.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO market_private.session_revisions
                       (exchange,session_date,open_at,close_at,valid_from_rev)
                       VALUES (%s,%s,%s,%s,%s)""",
                    session_rows,
                )
            with conn.cursor().copy(
                """COPY market_private.bar_revisions
                   (instrument_id,session_date,open,high,low,close,volume,
                    price_basis,source,record_hash,ingest_run_id,valid_from_rev)
                   FROM STDIN"""
            ) as copy:
                cutoff = one_year[0]
                for instrument_id in range(1, symbols + 1):
                    offset = instrument_id / 100
                    for index, session in enumerate(all_dates):
                        close = 50 + offset + index / 100 + math.sin(index / 7)
                        copy.write_row(
                            (
                                instrument_id,
                                session,
                                f"{close - 0.20:.6f}",
                                f"{close + 1.00:.6f}",
                                f"{close - 1.00:.6f}",
                                f"{close:.6f}",
                                1_000_000 + instrument_id,
                                "raw_verified",
                                "synthetic_scale",
                                f"scale-{instrument_id}-{session.isoformat()}",
                                ingest_id,
                                1 if session >= cutoff else 2,
                            )
                        )
            coverage_rows = []
            for revision, dates in ((1, one_year), (2, all_dates)):
                for instrument_id in range(1, symbols + 1):
                    coverage_rows.append(
                        (
                            revision,
                            instrument_id,
                            dates[0],
                            dates[-1],
                            len(dates),
                            len(dates),
                            0,
                            "verified",
                            dates[0],
                            dates[-1],
                            "raw_verified",
                            "synthetic_scale",
                            "verified",
                            Jsonb([]),
                        )
                    )
            with conn.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO market_private.coverage
                       (revision,instrument_id,start_date,end_date,expected_count,
                        present_count,missing_count,action_coverage,
                        action_coverage_start,action_coverage_end,price_basis,source,
                        calendar_status,warnings)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    coverage_rows,
                )
            conn.execute(
                "UPDATE market_private.revision_head SET revision=2 WHERE singleton"
            )
        conn.execute("ANALYZE market_private.bar_revisions")
        conn.execute("ANALYZE market_private.coverage")
        size = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    return {
        "event": "seed",
        "symbols": symbols,
        "sessions": len(all_dates),
        "bars": symbols * len(all_dates),
        "one_year_start": one_year[0].isoformat(),
        "three_year_start": all_dates[0].isoformat(),
        "end": end.isoformat(),
        "database_bytes": size,
    }


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def strategy() -> dict:
    close = {"field": "close"}
    sma = {"call": "sma", "args": [close, {"literal": 20}]}
    rsi = {"call": "rsi", "args": [close, {"literal": 14}]}
    return {
        "name": "v03-full-stack-scale",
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


def run_matrix(
    research_dsn: str,
    admin_dsn: str,
    repeats: int,
    only_years: int | None = None,
    only_symbols: int | None = None,
    start_repetition: int = 1,
) -> list[dict]:
    from coordinator.adapters import HTTP, Postgres
    from coordinator.engine import Engine, validate

    urls = {
        "market": "http://127.0.0.1:8001",
        "signal": "http://127.0.0.1:8002",
        "backtest": "http://127.0.0.1:8003",
        "evaluation": "http://127.0.0.1:8004",
    }
    store = Postgres(research_dsn)
    try:
        ids = [
            row["instrument_id"]
            for row in store.db.execute(
                """SELECT instrument_id FROM market_read.instruments_v1
                   WHERE ticker LIKE 'SCALE%' ORDER BY instrument_id"""
            )
        ]
        if len(ids) != 1000:
            raise SystemExit(f"expected 1000 scale instruments, found {len(ids)}")
        register = validate(
            {
                "mode": "register",
                "submission_id": str(uuid4()),
                "strategy": strategy(),
            }
        )
        http = HTTP(urls, seconds=300)
        try:
            registered = Engine(store, http).run(store.create(register))
        finally:
            http.http.close()
        version = registered["steps"]["register"]["result_ids"][
            "strategy_version_id"
        ]
        bounds = {}
        with psycopg.connect(admin_dsn, autocommit=True) as measurement:
            for revision in (1, 2):
                row = measurement.execute(
                    """SELECT min(start_date),max(end_date)
                       FROM market_read.coverage_v1 WHERE revision=%s""",
                    (revision,),
                ).fetchone()
                bounds[revision] = (row[0], row[1])
        results: list[dict] = []
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            initial_size = admin.execute(
                "SELECT pg_database_size(current_database())"
            ).fetchone()[0]
            for years, revision in ((1, 1), (3, 2)):
                if only_years is not None and years != only_years:
                    continue
                start, end = bounds[revision]
                for symbol_count in (100, 500, 1000):
                    if only_symbols is not None and symbol_count != only_symbols:
                        continue
                    timings: list[float] = []
                    for repetition in range(start_repetition, repeats + 1):
                        config = validate(
                            {
                                "mode": "batch_screen",
                                "submission_id": str(uuid4()),
                                "market_revision": revision,
                                "instrument_ids": ids[:symbol_count],
                                "strategy_version_ids": [version],
                                "as_of": end.isoformat(),
                                "diagnostics": False,
                                "evaluate_screening": True,
                                "continue_on_independent_failure": True,
                            }
                        )
                        client = HTTP(urls, seconds=1800)
                        started = time.perf_counter()
                        try:
                            manifest = Engine(store, client).run(store.create(config))
                        finally:
                            client.http.close()
                        seconds = time.perf_counter() - started
                        if manifest["state"] != "complete":
                            raise SystemExit(
                                f"benchmark workflow did not complete: {manifest}"
                            )
                        steps = manifest["steps"]
                        signal_id = steps["explorer/0/signals"]["result_ids"][
                            "signal_run_id"
                        ]
                        screening_id = steps["explorer/0/screen"]["result_ids"][
                            "screening_run_id"
                        ]
                        evaluation_id = steps["explorer/0/A"]["result_ids"][
                            "evaluation_run_id"
                        ]
                        counts = admin.execute(
                            """SELECT
                              (SELECT count(*) FROM signal_private.signal_rows WHERE signal_run_id=%s),
                              (SELECT count(*) FROM signal_private.screening_rows WHERE screening_run_id=%s),
                              (SELECT count(*) FROM evaluation_private.metrics WHERE evaluation_run_id=%s)""",
                            (signal_id, screening_id, evaluation_id),
                        ).fetchone()
                        timings.append(seconds)
                        row = {
                            "event": "run",
                            "symbols": symbol_count,
                            "years": years,
                            "sessions_read_per_symbol": 252 * years,
                            "repetition": repetition,
                            "seconds": round(seconds, 3),
                            "signal_rows_published": counts[0],
                            "screening_rows_published": counts[1],
                            "evaluation_metrics_published": counts[2],
                            "signal_summary": steps["explorer/0/signals"]["summary"],
                            "experiment_id": manifest["experiment_id"],
                            "signal_run_id": signal_id,
                            "screening_run_id": screening_id,
                            "evaluation_run_id": evaluation_id,
                        }
                        results.append(row)
                        print(json.dumps(row, sort_keys=True), flush=True)
                    summary = {
                        "event": "summary",
                        "symbols": symbol_count,
                        "years": years,
                        "repeats": len(timings),
                        "repetition_start": start_repetition,
                        "repetition_end": repeats,
                        "median_seconds": round(statistics.median(timings), 3),
                        "p95_seconds": round(percentile(timings, 0.95), 3),
                        "min_seconds": round(min(timings), 3),
                        "max_seconds": round(max(timings), 3),
                    }
                    results.append(summary)
                    print(json.dumps(summary, sort_keys=True), flush=True)
            final_size = admin.execute(
                "SELECT pg_database_size(current_database())"
            ).fetchone()[0]
            storage = {
                "event": "storage",
                "initial_database_bytes": initial_size,
                "final_database_bytes": final_size,
                "growth_bytes": final_size - initial_size,
            }
            results.append(storage)
            print(json.dumps(storage, sort_keys=True), flush=True)
        return results
    finally:
        store.db.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("seed", "run"))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 11, 30))
    parser.add_argument("--symbols", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--only-years", type=int, choices=(1, 3))
    parser.add_argument("--only-symbols", type=int, choices=(100, 500, 1000))
    parser.add_argument("--start-repetition", type=int, default=1)
    args = parser.parse_args()
    admin_dsn = os.getenv("QA_ADMIN_DSN")
    if not admin_dsn:
        parser.error("QA_ADMIN_DSN is required")
    if args.phase == "seed":
        print(json.dumps(seed(admin_dsn, args.end, args.symbols), sort_keys=True))
        return
    research_dsn = os.getenv("RESEARCH_TEST_DSN")
    if not research_dsn:
        parser.error("RESEARCH_TEST_DSN is required")
    if not 1 <= args.start_repetition <= args.repeats:
        parser.error("start repetition must be between one and repeats")
    run_matrix(
        research_dsn,
        admin_dsn,
        args.repeats,
        args.only_years,
        args.only_symbols,
        args.start_repetition,
    )


if __name__ == "__main__":
    main()
