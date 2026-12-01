"""Publish the controlled GOLD correction required by S3 replay acceptance.

Run only against a copied/disposable integrated database with the S1 HTTP worker
stopped. The script uses S1's normal runtime repository and publication path;
it does not write another service's schema.
"""

import argparse
import json
import os
from uuid import uuid4

from market_data.planned_ingest import execute_plan
from market_data.providers import FIXTURE
from market_data.repository import db, persist_stage, publish, submit


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--expected-head", type=int, required=True)
    args = parser.parse_args()
    if not os.getenv("MARKET_DATABASE_URL"):
        parser.error("MARKET_DATABASE_URL is required")

    with db() as conn:
        head = conn.execute(
            "SELECT revision FROM revision_head WHERE singleton"
        ).fetchone()["revision"]
        old_close = conn.execute(
            """SELECT b.close FROM market_read.daily_ohlcv_v1 b
               JOIN market_read.instruments_v1 i USING(instrument_id)
               WHERE i.ticker='GOLD' AND b.session_date='2024-07-02'
               AND b.valid_from_rev<=%s
               AND (b.valid_to_rev IS NULL OR %s<b.valid_to_rev)""",
            (args.expected_head, args.expected_head),
        ).fetchone()
    if head != args.expected_head:
        raise SystemExit(f"expected head {args.expected_head}, found {head}")
    if not old_close or str(old_close["close"]) != "12.000000000000":
        raise SystemExit("expected the accepted GOLD close of 12 at the parent revision")

    ingestion_payload = {
        "provider": "fixture",
        "tickers": ["GOLD"],
        "start_date": "2024-07-01",
        "end_date": "2024-07-03",
        "mode": "repair",
    }
    ingestion, created = submit(
        "ingestions", uuid4(), str(uuid4()), ingestion_payload
    )
    if not created:
        raise SystemExit("correction ingestion unexpectedly replayed an existing key")

    def corrected_fixture(tickers, start, end):
        return [
            dict(row, close=11 if row["date"] == "2024-07-02" else row["close"])
            for row in FIXTURE
            if row["ticker"] in tickers and start <= row["date"] <= end
        ]

    bars, scopes, quality = execute_plan(
        ingestion["canonical_payload"]["_plan"], fixture_fetch=corrected_fixture
    )
    with db() as conn:
        persist_stage(
            conn,
            ingestion["run_id"],
            ingestion_payload["provider"],
            bars,
            scopes,
            quality,
        )

    publication_payload = {
        "ingest_run_ids": [str(ingestion["run_id"])],
        "expected_parent_revision": args.expected_head,
        "allow_partial": False,
    }
    publication, created = submit(
        "publications", uuid4(), str(uuid4()), publication_payload
    )
    if not created:
        raise SystemExit("correction publication unexpectedly replayed an existing key")
    with db() as conn:
        publish(conn, publication["run_id"], publication_payload)
        finished = conn.execute(
            "SELECT result_ids,summary FROM jobs WHERE run_id=%s",
            (publication["run_id"],),
        ).fetchone()
        new_revision = finished["result_ids"]["market_revision"]
        new_close = conn.execute(
            """SELECT b.close FROM market_read.daily_ohlcv_v1 b
               JOIN market_read.instruments_v1 i USING(instrument_id)
               WHERE i.ticker='GOLD' AND b.session_date='2024-07-02'
               AND b.valid_from_rev<=%s
               AND (b.valid_to_rev IS NULL OR %s<b.valid_to_rev)""",
            (new_revision, new_revision),
        ).fetchone()["close"]
    if new_revision != args.expected_head + 1:
        raise SystemExit("correction did not create exactly one child revision")
    if finished["summary"]["changed_bars"] != 1 or str(new_close) != "11.000000000000":
        raise SystemExit("correction publication did not change exactly the expected bar")
    print(
        json.dumps(
            {
                "parent_revision": args.expected_head,
                "corrected_revision": new_revision,
                "ingest_run_id": str(ingestion["run_id"]),
                "publication_run_id": str(publication["run_id"]),
                "changed_bars": finished["summary"]["changed_bars"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
