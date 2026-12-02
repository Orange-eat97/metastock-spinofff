"""Run in the real S1 dependency environment; no database is needed."""
from uuid import uuid4
import pytest
from pydantic import ValidationError
from market_data.api import Ingest, IngestJob, enqueue, capabilities
from market_data.domain import digest


def test_api_canonical_hash_and_capability(monkeypatch):
    legacy=dict(provider='yahoo',tickers=['TEST'],start_date=None,end_date=None,mode='refresh')
    captured=[]
    def submit(operation, request_id, key, payload):
        captured.append(payload)
        return dict(run_id=uuid4(),status='pending',result_ids={},warnings=[],error=None),True
    monkeypatch.setattr('market_data.api.submit',submit)
    for p in (legacy,legacy|{'action_policy':'refuse'},legacy|{'action_policy':'allow_reported'}):
        job=IngestJob(request_id=uuid4(),idempotency_key='policy',payload=p)
        assert enqueue('ingestions',job).status_code==202
    assert captured[:2]==[legacy,legacy] and digest(captured[0])==digest(legacy)
    assert captured[2]==legacy|{'action_policy':'allow_reported'}
    assert digest(captured[2])!=digest(legacy)
    with pytest.raises(ValidationError):
        Ingest(**(legacy|{'provider':'fixture','action_policy':'allow_reported'}))
    with pytest.raises(ValidationError):
        Ingest(**(legacy|{'action_policy':'invented'}))
    limits=capabilities()['provider_limits']['yahoo']
    assert limits['action_policy']=='refuse' and limits['exchange']=='XNYS'
    assert set(limits['action_policies'])=={'refuse','allow_reported'}
    assert set(limits['exchanges'])=={'XNYS','XNAS'}
