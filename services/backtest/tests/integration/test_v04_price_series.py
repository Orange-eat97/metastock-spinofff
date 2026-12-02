"""Opt-in worker/SQL checks on the lead's disposable v0.4 stack.

Only published producer data are consumed. No provider calls or fixture writes.
Never run the crash/restart/correction preparation against an active UAT volume.
"""
import json
import os
from decimal import Decimal as D
from uuid import UUID, uuid4

import pytest

from backtest.adapters.postgres import db
from backtest.domain.execution import Payload, canonical, digest
from test_v03_live_replay import request, submit, terminal, snapshot, normalized, setting

pytestmark = pytest.mark.skipif(not os.getenv("BACKTEST_DATABASE_URL"), reason="requires disposable v0.4 runtime DB and worker")
CORE = {"PRICE_SERIES_HYPOTHETICAL", "CORPORATE_ACTION_ACCOUNTING_NOT_MODELED"}


def manifest(conn, run):
    return conn.execute("SELECT backtest_run_id,signal_run_id,market_revision,start_date,end_date,execution_config,config_hash,"
                        "execution_semantics,input_manifest,warnings,backend_version,summary FROM backtest_read.runs_v1 WHERE backtest_run_id=%s",
                        (run,)).fetchone()


def from_manifest(m):
    return dict(signal_run_id=str(m["signal_run_id"]), market_revision=m["market_revision"],
                start_date=m["start_date"].isoformat(), end_date=m["end_date"].isoformat(), execution=dict(m["execution_config"]))


def fixture_payload(fixture, mode=None):
    cfg = dict(initial_cash="1000", quantity=10, use_exit_signal=True)
    if mode is not None:
        cfg["research_mode"] = mode
    return dict(signal_run_id=fixture["signal_run_id"], market_revision=fixture["market_revision"],
                start_date="2024-07-01", end_date="2024-07-03", execution=cfg)


def test_real_worker_partial_price_series_and_policy_conflict():
    f = json.loads(setting("BACKTEST_V04_FIXTURE"))
    ids = f["ids"]
    assert set(ids) == {"action", "unknown", "invalid"} and len(set(ids.values())) == 3
    assert request("/health/ready")[0] == 200
    code, capabilities = request("/v1/capabilities")
    assert code == 200 and capabilities["execution_semantics"] == "hypothetical-1"
    assert set(capabilities["research_modes"]) == {"strict", "price_series"}
    assert capabilities["execution_semantics_by_mode"]["price_series"] == "hypothetical-price-series-1"
    strict = fixture_payload(f)
    strict_envelope, job = submit(strict)
    strict_state = terminal(job["run_id"])
    assert strict_state["status"] == "failed" and strict_state["error"]["code"] == "ALL_INSTRUMENTS_UNAVAILABLE"
    with db() as conn:
        assert manifest(conn, UUID(job["run_id"])) is None
        assert all(not rows for rows in snapshot(conn, UUID(job["run_id"])).values())
    relaxed = fixture_payload(f, "price_series")
    code, error = request("/v1/backtests", dict(request_id=str(uuid4()), idempotency_key=strict_envelope["idempotency_key"], payload=relaxed))
    assert code == 409 and error["code"] == "IDEMPOTENCY_CONFLICT"
    env, accepted = submit(relaxed)
    state = terminal(accepted["run_id"])
    assert state["status"] == "succeeded" and state["summary"]["partial"] is True
    assert state["summary"]["succeeded"] == 2 and state["summary"]["unavailable"] == 1
    assert CORE | {"UNKNOWN_ACTION_COVERAGE", "REPORTED_CORPORATE_ACTIONS"} <= set(state["warnings"])
    code, repeated = request("/v1/backtests", env)
    assert code == 200 and repeated["run_id"] == accepted["run_id"]
    with db() as conn:
        run_id = UUID(accepted["run_id"])
        m = manifest(conn, run_id)
        assert m["execution_semantics"] == "hypothetical-price-series-1"
        assert m["market_revision"] == f["market_revision"] and str(m["signal_run_id"]) == f["signal_run_id"]
        assert m["execution_config"]["research_mode"] == "price_series"
        assert m["config_hash"] == digest(canonical(Payload.model_validate(relaxed).execution))
        assert m["backend_version"] == "0.6.5"
        assert m["warnings"] == state["warnings"]
        evidence = m["input_manifest"]["instrument_inputs"]
        assert set(evidence) == {str(v) for v in ids.values()}
        assert evidence[str(ids["action"])]["action_count"] > 0
        assert evidence[str(ids["unknown"])]["action_coverage"] == "unknown"
        rows = snapshot(conn, run_id)
        results = {r["instrument_id"]: r for r in rows["instrument_results"]}
        assert set(results) == set(ids.values())
        for label in ("action", "unknown"):
            id_ = ids[label]
            r = results[id_]
            assert r["status"] == "succeeded" and r["price_basis"] == evidence[str(id_)]["price_basis"]
            assert evidence[str(id_)]["source"] and CORE <= set(w for w in r["warnings"] if isinstance(w, str))
            assert (r["initial_cash"], r["final_equity"], r["realised_pnl"], r["open_quantity"], r["trade_count"]) == (D(1000), D(1020), D(20), 0, 1)
            fills = [x for x in rows["fills"] if x["instrument_id"] == id_]
            assert [(x["side"], x["quantity"], x["price"], x["fee"]) for x in fills] == [("buy", 10, D(11), D(0)), ("sell", 10, D(13), D(0))]
            assert [x["equity"] for x in rows["equity"] if x["instrument_id"] == id_] == [D(1000), D(1010), D(1020)]
        invalid = results[ids["invalid"]]
        assert invalid["status"] == "unavailable" and invalid["reason"] == "MISSING_SESSION"
        assert invalid["final_equity"] is None and invalid["realised_pnl"] is None and invalid["unrealised_pnl"] is None
        assert all(not any(x["instrument_id"] == ids["invalid"] for x in rows[v]) for v in ("orders", "fills", "trades", "equity"))


def test_legacy_job_replays_with_omission_or_explicit_strict():
    run_id = UUID(setting("BACKTEST_V04_LEGACY_RUN_ID"))
    key = setting("BACKTEST_V04_LEGACY_KEY")
    with db() as conn:
        before = manifest(conn, run_id)
        rows = snapshot(conn, run_id)
    assert before and before["execution_semantics"] == "hypothetical-1"
    assert "research_mode" not in before["execution_config"]
    for explicit in (False, True):
        payload = from_manifest(before)
        if explicit:
            payload["execution"]["research_mode"] = "strict"
        code, state = request("/v1/backtests", dict(request_id=str(uuid4()), idempotency_key=key, payload=payload))
        assert code == 200 and state["run_id"] == str(run_id) and state["status"] == "succeeded"
    payload = from_manifest(before)
    payload["execution"]["research_mode"] = "price_series"
    code, error = request("/v1/backtests", dict(request_id=str(uuid4()), idempotency_key=key, payload=payload))
    assert code == 409 and error["code"] == "IDEMPOTENCY_CONFLICT"
    with db() as conn:
        assert manifest(conn, run_id) == before and snapshot(conn, run_id) == rows


def test_price_series_pending_job_survives_worker_restart():
    # Lead records pending while worker stopped and starts fresh worker; this test
    # verifies the resulting persisted policy, not that a process was killed.
    run = UUID(setting("BACKTEST_V04_PENDING_RUN_ID"))
    key = setting("BACKTEST_V04_PENDING_KEY")
    p = json.loads(setting("BACKTEST_V04_PENDING_PAYLOAD"))
    assert Payload.model_validate(p).execution.research_mode == "price_series"
    state = terminal(str(run))
    assert state["status"] == "succeeded" and CORE <= set(state["warnings"])
    with db() as conn:
        m = manifest(conn, run)
        assert m["execution_semantics"] == "hypothetical-price-series-1"
        assert m["execution_config"] == canonical(Payload.model_validate(p).execution)
    code, replay = request("/v1/backtests", dict(request_id=str(uuid4()), idempotency_key=key, payload=p))
    assert code == 200 and replay["run_id"] == str(run)


def test_relaxed_revision_replays_with_upstream_http_stopped():
    old = UUID(setting("BACKTEST_V04_REPLAY_RUN_ID"))
    new_revision = int(setting("BACKTEST_V04_CORRECTED_REVISION"))
    assert setting("BACKTEST_V04_UPSTREAM_STOPPED") == "1"
    instrument = int(setting("BACKTEST_V04_CORRECTED_INSTRUMENT"))
    with db() as conn:
        before = manifest(conn, old)
        assert before["execution_semantics"] == "hypothetical-price-series-1" and new_revision > before["market_revision"]
        original = snapshot(conn, old)
        assert instrument in {r["instrument_id"] for r in original["instrument_results"]}
        def close_at(revision):
            return conn.execute("SELECT close FROM market_read.daily_ohlcv_v1 WHERE instrument_id=%s AND session_date='2024-07-02' "
                "AND valid_from_rev<=%s AND (valid_to_rev IS NULL OR %s<valid_to_rev)", (instrument, revision, revision)).fetchone()["close"]
        assert close_at(before["market_revision"]) == D(12) and close_at(new_revision) == D(11)
    _, job = submit(from_manifest(before))
    assert terminal(job["run_id"])["status"] == "succeeded"
    with db() as conn:
        replay = UUID(job["run_id"])
        assert replay != old and manifest(conn, old) == before and snapshot(conn, old) == original
        after = manifest(conn, replay)
        assert {k:v for k,v in after.items() if k != "backtest_run_id"} == {k:v for k,v in before.items() if k != "backtest_run_id"}
        assert normalized(snapshot(conn, replay)) == normalized(original)
