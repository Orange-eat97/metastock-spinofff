"""Repository and HTTP shape tests with real psycopg types, mocked connection only."""
from unittest.mock import MagicMock, Mock
from uuid import UUID

import pytest

from backtest.domain.execution import Fault, Envelope, Payload, canonical, digest
LEGACY_PAYLOAD = {
    "signal_run_id": "00000000-0000-0000-0000-000000000014",
    "market_revision": 1, "start_date": "2024-07-01", "end_date": "2024-07-03",
    "execution": {"mode": "independent_long", "initial_cash": "10000", "quantity": 10,
        "target_return": "0.2", "use_exit_signal": False, "max_holding_sessions": None,
        "commission_fixed": "0", "commission_rate": "0", "slippage_bps": "0",
        "fill_policy": "next_session_open", "end_policy": "mark_to_market"},
}
LEGACY_REQUEST_HASH = "71f43556658768f43be863c8b1ff6140729e9052ea0eece48a8da0b066c01e4b"
LEGACY_CONFIG_HASH = "90df7538845c272c5cd59a7d9b4b66674840fcc9dea2df94ca4600493c86052e"


def legacy(**options):
    return Payload.model_validate(dict(LEGACY_PAYLOAD, execution=dict(LEGACY_PAYLOAD["execution"], **options)))



def test_repository_replays_old_hash_and_conflicts_on_opt_in():
    from backtest.adapters.postgres import Repository
    repo = Repository(Mock())
    row = dict(run_id=UUID(int=5), status="succeeded", request_hash=LEGACY_REQUEST_HASH)
    repo.by_key = Mock(return_value=row)
    assert repo.replay("old", digest(canonical(legacy()))) is row
    assert repo.replay("old", digest(canonical(legacy(research_mode="strict")))) is row
    with pytest.raises(Fault) as exc:
        repo.replay("old", digest(canonical(legacy(research_mode="price_series"))))
    assert exc.value.code == "IDEMPOTENCY_CONFLICT" and exc.value.status == 409


def test_submit_and_claim_use_persisted_opt_in():
    from backtest.adapters.postgres import Repository
    from psycopg.types.json import Jsonb
    conn = MagicMock()
    repo = Repository(conn)
    p = legacy(research_mode="price_series")
    env = Envelope(request_id=UUID(int=7), idempotency_key="new", payload=p)
    repo.replay = Mock(return_value={"run_id": UUID(int=9)})
    repo.submit(env)
    args = conn.execute.call_args.args[1]
    assert isinstance(args[3], Jsonb)
    stored = args[3].obj
    assert stored == canonical(p) and stored["execution"]["research_mode"] == "price_series"
    assert args[4] == digest(stored)
    conn.execute.return_value.fetchone.return_value = dict(run_id=UUID(int=9), canonical_payload=stored)
    job = repo.claim(UUID(int=10))
    assert Payload.model_validate(job["canonical_payload"]).execution.research_mode == "price_series"


@pytest.mark.parametrize("mode", ["strict", "price_series"])
def test_publish_stores_policy_specific_manifest_and_job_warnings(mode):
    from backtest.adapters.postgres import Repository
    conn = MagicMock()
    counts, invalid, update = Mock(), Mock(), Mock()
    counts.fetchall.return_value = [dict(status="succeeded", n=1)]
    invalid.fetchone.return_value = dict(n=0)
    update.rowcount = 1
    conn.execute.side_effect = [counts, invalid, update]
    repo = Repository(conn)
    repo._insert = Mock()
    p = legacy(research_mode=mode)
    m = dict(signal={}, market={}, universe=[1])
    if mode == "price_series":
        m.update(research_mode=mode, instrument_inputs={"1": dict(price_basis="vendor_reported_unverified", source="yahoo",
            warnings=["UNKNOWN_ACTION_COVERAGE", "REPORTED_CORPORATE_ACTIONS"])})
    summary = dict(succeeded=1, unavailable=0, unavailable_reasons={}, partial=False)
    repo.publish(UUID(int=11), p, m, summary)
    table, rows = repo._insert.call_args.args
    assert table == "runs" and len(rows) == 1
    r = rows[0]
    assert r["input_manifest"] == m and r["market_revision"] == 1 and r["signal_run_id"] == p.signal_run_id
    assert r["backend_version"] == "0.6.5"
    assert r["config_hash"] == digest(r["execution_config"])
    assert conn.execute.call_args.args[1][1].obj == r["warnings"]
    if mode == "strict":
        assert r["execution_semantics"] == "hypothetical-1"
        assert r["execution_config"] == LEGACY_PAYLOAD["execution"] and r["config_hash"] == LEGACY_CONFIG_HASH
    else:
        assert r["execution_semantics"] == "hypothetical-price-series-1"
        assert r["execution_config"]["research_mode"] == "price_series"
        assert {"PRICE_SERIES_HYPOTHETICAL", "CORPORATE_ACTION_ACCOUNTING_NOT_MODELED", "UNKNOWN_ACTION_COVERAGE", "REPORTED_CORPORATE_ACTIONS"} <= set(r["warnings"])


def test_unavailable_row_never_invents_zero_performance():
    from backtest.adapters.postgres import Repository
    repo = Repository(Mock())
    repo._insert = Mock()
    repo.unavailable(UUID(int=12), 1, "MISSING_SESSION", 1000, warnings=["PRICE_SERIES_HYPOTHETICAL"], basis="vendor_reported_unverified")
    row = repo._insert.call_args.args[1][0]
    assert row["status"] == "unavailable" and row["reason"] == "MISSING_SESSION"
    assert row["price_basis"] == "vendor_reported_unverified" and row["warnings"] == ["PRICE_SERIES_HYPOTHETICAL"]
    assert not {"final_equity", "realised_pnl", "unrealised_pnl", "trade_count", "open_quantity"} & set(row)


def test_capability_and_schema_are_additive():
    from backtest.api.routes import app, capabilities
    c = capabilities()
    assert c["execution_semantics"] == "hypothetical-1" and c["corporate_actions"] is False
    assert c["research_modes"] == ["strict", "price_series"]
    assert c["execution_semantics_by_mode"] == {"strict": "hypothetical-1", "price_series": "hypothetical-price-series-1"}
    schema = app.openapi()["components"]["schemas"]["Execution"]
    assert schema["properties"]["research_mode"]["default"] == "strict"
    assert set(schema["properties"]["research_mode"]["enum"]) == {"strict", "price_series"}
    assert "research_mode" not in schema.get("required", [])
