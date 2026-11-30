"""Run on the isolated integrated QA stack after the baseline GOLD test."""
import os
import time
from uuid import uuid4
import pytest

DSN=os.getenv('MARKET_TEST_DSN')
pytestmark=pytest.mark.skipif(not DSN,reason='requires integrated live QA market service')


def test_gold_refresh_noop():
    import httpx
    with httpx.Client(base_url=os.getenv('MARKET_TEST_URL','http://127.0.0.1:8001'),timeout=10,trust_env=False) as client:
        def run(op,payload,key=None):
            req={'request_id':str(uuid4()),'idempotency_key':key or str(uuid4()),'payload':payload}
            response=client.post('/v1/'+op,json=req)
            assert response.status_code in (200,202),response.text
            run_id=response.json()['run_id']
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                s=client.get('/v1/runs/'+run_id).json()
                if s['status'] in ('succeeded','failed'):
                    assert s['status']=='succeeded',s
                    return req,s
                time.sleep(.05)
            pytest.fail('Market job timed out')
        h=client.get('/v1/datasets/head'); h.raise_for_status(); parent=h.json()['revision']
        p=dict(provider='fixture',tickers=['GOLD'],mode='refresh',start_date='2024-07-01',end_date='2024-07-03')
        req,ing=run('ingestions',p)
        again=client.post('/v1/ingestions',json=req)
        assert again.status_code==200 and again.json()['run_id']==ing['run_id']
        assert ing['summary']['planning_parent']==parent
        assert ing['summary']['requested_symbols']['GOLD']['ranges']==[['2024-07-01','2024-07-03']]
        pub={'ingest_run_ids':[ing['result_ids']['ingest_run_id']],'expected_parent_revision':parent,'allow_partial':False}
        pub_req,s=run('publications',pub)
        assert s['result_ids']['market_revision']==parent and s['summary']['changed_bars']==0
        assert client.post('/v1/publications',json=pub_req).json()['run_id']==s['run_id']
