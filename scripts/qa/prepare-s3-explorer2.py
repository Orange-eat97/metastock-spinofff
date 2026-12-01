"""Publish the exact mixed S3 fixture and create its real Explorer 2 signal run.

This lead-owned fixture is for a disposable integrated stack only. All S1 rows,
coverage and actions commit in the same owner/runtime transaction before S2 is
called through its public API.
"""

import argparse
import json
import os
import time
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb

from market_data.repository import db, persist_stage, publish, submit
from market_data.staging import stage


DATES = ("2024-07-01", "2024-07-02", "2024-07-03")
TICKERS = {
    "clean": "V03CLEAN",
    "adjusted": "V03ADJUSTED",
    "unknown_coverage": "V03UNKNOWN2",
    "unverified_basis": "V03BASIS",
    "split": "V03SPLIT",
    "dividend": "V03DIVIDEND",
    "gap": "V03GAP2",
    "zero": "V03ZERO2",
}


def rows(tickers):
    result = []
    prices = ((10, 11, 9, 10), (11, 12, 10, 12), (13, 13, 13, 13))
    for ticker in tickers:
        for index, (day, price) in enumerate(zip(DATES, prices)):
            if ticker == TICKERS["gap"] and day == "2024-07-02":
                continue
            open_, high, low, close = price
            result.append(
                {
                    "ticker": ticker,
                    "date": day,
                    "open": open_,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": 0
                    if ticker == TICKERS["zero"] and index == 1
                    else 100,
                }
            )
    return result


def wait(client, operation, payload):
    envelope = {
        "request_id": str(uuid4()),
        "idempotency_key": str(uuid4()),
        "payload": payload,
    }
    response = client.post(f"/v1/{operation}", json=envelope)
    if response.status_code not in (200, 202):
        raise SystemExit(f"S2 {operation} rejected: {response.status_code} {response.text}")
    run_id = response.json()["run_id"]
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        state = client.get(f"/v1/runs/{run_id}").json()
        if state["status"] in ("succeeded", "failed"):
            if state["status"] != "succeeded":
                raise SystemExit(f"S2 {operation} failed: {state}")
            return state
        time.sleep(0.05)
    raise SystemExit(f"S2 {operation} did not become terminal")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--expected-head", type=int, required=True)
    parser.add_argument("--signal-url", default="http://127.0.0.1:8002")
    args = parser.parse_args()
    if not os.getenv("MARKET_DATABASE_URL"):
        parser.error("MARKET_DATABASE_URL is required")

    with db() as conn:
        head = conn.execute(
            "SELECT revision FROM revision_head WHERE singleton"
        ).fetchone()["revision"]
    if head != args.expected_head:
        raise SystemExit(f"expected head {args.expected_head}, found {head}")

    groups = {
        "raw_verified": [
            TICKERS[name]
            for name in (
                "clean",
                "unknown_coverage",
                "split",
                "dividend",
                "gap",
                "zero",
            )
        ],
        "vendor_split_adjusted": [TICKERS["adjusted"]],
        "vendor_reported_unverified": [TICKERS["unverified_basis"]],
    }
    ingest_ids = []
    for basis, tickers in groups.items():
        payload = {
            "provider": "fixture",
            "tickers": tickers,
            "start_date": DATES[0],
            "end_date": DATES[-1],
            "mode": "repair",
        }
        job, created = submit("ingestions", uuid4(), str(uuid4()), payload)
        if not created:
            raise SystemExit("fixture ingestion unexpectedly replayed")
        bars, scopes, report = stage(
            rows(tickers),
            "XNYS",
            "fixture",
            basis,
            (tickers, DATES[0], DATES[-1]),
        )
        with db() as conn:
            persist_stage(conn, job["run_id"], "fixture", bars, scopes, report)
        ingest_ids.append(str(job["run_id"]))

    publication_payload = {
        "ingest_run_ids": ingest_ids,
        "expected_parent_revision": args.expected_head,
        "allow_partial": False,
    }
    publication, created = submit(
        "publications", uuid4(), str(uuid4()), publication_payload
    )
    if not created:
        raise SystemExit("fixture publication unexpectedly replayed")
    with db() as conn:
        publish(conn, publication["run_id"], publication_payload)
        pub = conn.execute(
            "SELECT result_ids,summary FROM jobs WHERE run_id=%s",
            (publication["run_id"],),
        ).fetchone()
        revision = pub["result_ids"]["market_revision"]
        if revision != args.expected_head + 1:
            raise SystemExit("mixed fixture did not create one child revision")
        ids = {
            row["ticker"]: row["instrument_id"]
            for row in conn.execute(
                """SELECT ticker,instrument_id FROM market_read.instruments_v1
                   WHERE ticker=ANY(%s) AND valid_from_rev<=%s
                   AND (valid_to_rev IS NULL OR %s<valid_to_rev)""",
                (list(TICKERS.values()), revision, revision),
            )
        }
        if set(ids) != set(TICKERS.values()):
            raise SystemExit("not all mixed-fixture instruments were published")

        verified = [ticker for label, ticker in TICKERS.items() if label != "unknown_coverage"]
        conn.execute(
            """UPDATE coverage SET action_coverage='verified',
                   action_coverage_start=%s,action_coverage_end=%s
               WHERE revision=%s AND instrument_id=ANY(%s)""",
            (DATES[0], DATES[-1], revision, [ids[ticker] for ticker in verified]),
        )
        conn.execute(
            """UPDATE coverage SET action_coverage='unknown',
                   action_coverage_start=NULL,action_coverage_end=NULL
               WHERE revision=%s AND instrument_id=%s""",
            (revision, ids[TICKERS["unknown_coverage"]]),
        )
        conn.execute(
            """INSERT INTO action_revisions
               (action_id,instrument_id,action_type,ex_date,ratio,amount,currency,valid_from_rev)
               VALUES (%s,%s,'split',%s,2,NULL,NULL,%s),
                      (%s,%s,'dividend',%s,NULL,0.25,'USD',%s)""",
            (
                uuid4(), ids[TICKERS["split"]], DATES[1], revision,
                uuid4(), ids[TICKERS["dividend"]], DATES[1], revision,
            ),
        )
        conn.execute(
            "UPDATE dataset_revisions SET provenance=provenance||%s WHERE revision=%s",
            (Jsonb({"fixture": "s3-v03-mixed-1"}), revision),
        )

    strategy = {
        "name": "s3-v03-mixed-explorer2",
        "semantics_version": "explorer-2",
        "entry": {
            "call": "lt",
            "args": [
                {
                    "call": "div",
                    "args": [
                        {"literal": 1},
                        {
                            "call": "sub",
                            "args": [{"field": "close"}, {"literal": 12}],
                        },
                    ],
                },
                {"literal": 0},
            ],
        },
        "exit": {
            "call": "eq",
            "args": [{"field": "close"}, {"literal": 12}],
        },
        "outputs": {"close": {"field": "close"}},
    }
    with httpx.Client(base_url=args.signal_url, timeout=15, trust_env=False) as client:
        registered = wait(client, "strategies", strategy)
        signal = wait(
            client,
            "signals",
            {
                "strategy_version_id": registered["result_ids"]["strategy_version_id"],
                "market_revision": revision,
                "instrument_ids": sorted(ids.values()),
                "start_date": DATES[0],
                "end_date": DATES[-1],
                "diagnostics": True,
            },
        )
    print(
        json.dumps(
            {
                "ids": {label: ids[ticker] for label, ticker in TICKERS.items()},
                "market_revision": revision,
                "signal_run_id": signal["result_ids"]["signal_run_id"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
