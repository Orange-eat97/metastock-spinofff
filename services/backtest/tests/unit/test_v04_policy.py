"""Fixed v0.3 hashes and v0.4 policy validation, without a DB or simulator."""
from datetime import date
from unittest.mock import Mock
from uuid import UUID

import pytest
from pydantic import ValidationError

from backtest.application.admit import admit
from backtest.domain.execution import Execution, Envelope, Payload, Fault, canonical, digest, check_costs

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


def test_legacy_hashes_and_canonical_payload_unchanged():
    p = legacy()
    assert canonical(p) == LEGACY_PAYLOAD
    assert digest(canonical(p)) == LEGACY_REQUEST_HASH
    assert digest(canonical(p.execution)) == LEGACY_CONFIG_HASH
    assert p.execution.research_mode == "strict"


def test_explicit_strict_is_identical_to_omission():
    p = legacy(research_mode="strict")
    assert canonical(p) == LEGACY_PAYLOAD
    assert digest(canonical(p)) == LEGACY_REQUEST_HASH
    assert digest(canonical(p.execution)) == LEGACY_CONFIG_HASH


def test_price_series_persisted_roundtrip_distinct_hash():
    p = legacy(research_mode="price_series")
    expected = dict(LEGACY_PAYLOAD, execution=dict(LEGACY_PAYLOAD["execution"], research_mode="price_series"))
    assert canonical(p) == expected
    assert canonical(p.execution) == expected["execution"]
    assert digest(canonical(p)) != LEGACY_REQUEST_HASH
    assert digest(canonical(p.execution)) != LEGACY_CONFIG_HASH
    restored = Payload.model_validate(canonical(p))
    assert restored.execution.research_mode == "price_series"
    assert canonical(restored) == canonical(p)


@pytest.mark.parametrize("value", [None, True, "relaxed", "PRICE_SERIES", ""])
def test_unknown_policy_rejected(value):
    with pytest.raises(ValidationError):
        legacy(research_mode=value)


def test_old_terminal_replay_precedes_upstream_admission():
    repo, reader = Mock(), Mock()
    old = dict(status="succeeded", run_id=UUID(int=3), request_hash=LEGACY_REQUEST_HASH)
    repo.replay.return_value = old
    envelope = Envelope(request_id=UUID(int=1), idempotency_key="legacy", payload=legacy(research_mode="strict"))
    assert admit(envelope, reader, repo) is old
    repo.replay.assert_called_once_with("legacy", LEGACY_REQUEST_HASH)
    reader.admit.assert_not_called()
    repo.submit.assert_not_called()


def test_relaxed_policy_does_not_enable_costs():
    with pytest.raises(Fault) as exc:
        check_costs(Execution(research_mode="price_series", commission_rate="0.001"))
    assert exc.value.code == "UNSUPPORTED_COSTS"


def test_publication_warnings_and_semantics_are_policy_specific():
    from backtest.domain.execution import EXECUTION_SEMANTICS_BY_MODE
    from backtest.domain.quality import publication_warnings
    original = ["HYPOTHETICAL_INDEPENDENT_POSITIONS", "FIXED_UNIVERSE_SURVIVORSHIP_RISK"]
    assert publication_warnings("strict", {}, False) == original
    assert publication_warnings("strict", {}, True) == original + ["PARTIAL_UNIVERSE"]
    assert EXECUTION_SEMANTICS_BY_MODE == {"strict": "hypothetical-1", "price_series": "hypothetical-price-series-1"}
    m = {"instrument_inputs": {"1": {"warnings": ["UNKNOWN_ACTION_COVERAGE", "RETROSPECTIVE", "RETROSPECTIVE_ADJUSTMENT", "PROVIDER_SPECIFIC_DETAIL"]},
                               "2": {"warnings": ["UNKNOWN_ACTION_COVERAGE", "REPORTED_CORPORATE_ACTIONS"]}}}
    result = publication_warnings("price_series", m, True)
    assert result == original + ["PARTIAL_UNIVERSE", "PRICE_SERIES_HYPOTHETICAL", "CORPORATE_ACTION_ACCOUNTING_NOT_MODELED",
                                 "UNKNOWN_ACTION_COVERAGE", "REPORTED_CORPORATE_ACTIONS", "RETROSPECTIVE_ADJUSTMENT", "RETROSPECTIVE"]
    assert "PROVIDER_SPECIFIC_DETAIL" in m["instrument_inputs"]["1"]["warnings"]
