"""Application policy tests; mocked ports, not a numerical or database test."""
from datetime import date
from unittest.mock import Mock
from uuid import UUID

import pytest

from backtest.application.admit import admit
from backtest.application.simulate import simulate
from backtest.domain.events import Result
from backtest.domain.execution import Envelope, Fault, Payload, canonical, digest

RUN = UUID(int=10)
P = Payload(signal_run_id=UUID(int=20), market_revision=1,
            start_date=date(2024, 7, 1), end_date=date(2024, 7, 3))


def test_partial_universe_preserves_reason_and_never_simulates_unavailable():
    reader, repo, simulator = Mock(), Mock(), Mock()
    manifest = dict(universe=[1, 2])
    reader.admit.return_value = manifest
    reader.batches.return_value = iter([(1, (["bar"], [None], [False], ["RETROSPECTIVE_ADJUSTMENT"], "vendor_split_adjusted"), None),
        (2, None, Fault("ACTION_COVERAGE_UNKNOWN", "Unverified"))])
    result = Result()
    simulator.run.return_value = result
    simulate(RUN, P, reader, repo, simulator)
    simulator.run.assert_called_once_with(["bar"], [None], [False], P.execution, RUN, 1)
    repo.stage.assert_called_once_with(RUN, 1, result, "vendor_split_adjusted")
    assert result.warnings == ["RETROSPECTIVE_ADJUSTMENT"]
    repo.unavailable.assert_called_once_with(RUN, 2, "ACTION_COVERAGE_UNKNOWN", P.execution.initial_cash)
    repo.publish.assert_called_once_with(RUN, P, manifest, dict(succeeded=1, unavailable=1,
        unavailable_reasons={"ACTION_COVERAGE_UNKNOWN": 1}, partial=True))


def test_all_unavailable_cannot_publish_success():
    reader, repo, simulator = Mock(), Mock(), Mock()
    reader.admit.return_value = dict(universe=[1])
    reader.batches.return_value = iter([(1, None, Fault("CORPORATE_ACTION", "Split"))])
    with pytest.raises(Fault) as exc:
        simulate(RUN, P, reader, repo, simulator)
    assert exc.value.code == "ALL_INSTRUMENTS_UNAVAILABLE" and "CORPORATE_ACTION" in str(exc.value)
    repo.unavailable.assert_called_once()
    simulator.run.assert_not_called()
    repo.stage.assert_not_called()
    repo.publish.assert_not_called()


def test_existing_terminal_job_replayed_before_upstream_read():
    reader, repo = Mock(), Mock()
    envelope = Envelope(request_id=UUID(int=1), idempotency_key="retry", payload=P)
    old = dict(run_id=RUN, status="failed", error={"code": "WORKER_LOST"})
    repo.replay.return_value = old
    assert admit(envelope, reader, repo) is old
    repo.replay.assert_called_once_with("retry", digest(canonical(P)))
    reader.admit.assert_not_called()
    repo.submit.assert_not_called()
