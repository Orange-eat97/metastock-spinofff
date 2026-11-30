"""Live v0.3 refresh-to-batch acceptance with mixed Explorer semantics."""
import copy
import os
from uuid import uuid4

import pytest

from coordinator.adapters import HTTP, Postgres
from coordinator.engine import Engine, Pending, validate


DSN=os.getenv('RESEARCH_TEST_DSN')
URLS={
    'market':os.getenv('MARKET_URL','http://127.0.0.1:8001'),
    'signal':os.getenv('SIGNAL_URL','http://127.0.0.1:8002'),
    'backtest':os.getenv('BACKTEST_URL','http://127.0.0.1:8003'),
    'evaluation':os.getenv('EVALUATION_URL','http://127.0.0.1:8004'),
}
pytestmark=pytest.mark.skipif(not DSN,reason='requires the isolated integrated Coordinator runtime DSN')

V1={
    'name':'v03-live-explorer-1','semantics_version':'explorer-1',
    'entry':{'call':'gt','args':[{'field':'close'},{'literal':0}]},'exit':None,
    'outputs':{'close':{'field':'close'}},
}
V2={
    'name':'v03-live-explorer-2-talib','semantics_version':'explorer-2',
    'entry':{'call':'gt','args':[{'field':'close'},{'call':'sma','args':[{'field':'close'},{'literal':2}]}]},
    'exit':None,
    'outputs':{'sma2':{'call':'sma','args':[{'field':'close'},{'literal':2}]}},
}


class LoseScreeningResponse(HTTP):
    """Lose one response after a real screening POST was accepted."""
    def __init__(self,urls):
        super().__init__(urls,seconds=120); self.lost=False
    def submit(self,service,operation,envelope):
        result=super().submit(service,operation,envelope)
        if operation=='screenings' and not self.lost:
            self.lost=True
            raise Pending('TEST_SCREENING_RESPONSE_LOST')
        return result


def create(store,config):
    return store.create(validate(config))


def register(store,http,strategy):
    eid=create(store,{'mode':'register','submission_id':str(uuid4()),'strategy':strategy})
    manifest=Engine(store,http).run(eid)
    assert manifest['state']=='complete'
    return manifest['steps']['register']['result_ids']['strategy_version_id']


def test_live_refresh_batch_mixed_versions_pinning_and_recovery():
    store=Postgres(DSN); http=LoseScreeningResponse(URLS)
    try:
        v1=register(store,http,V1); v2=register(store,http,V2)
        config={
            'mode':'batch_screen','submission_id':str(uuid4()),
            'tickers':['GOLD'],'as_of':'2024-07-03',
            'refresh':{'provider':'fixture','tickers':['GOLD'],'mode':'refresh',
                       'start_date':'2024-07-01','end_date':'2024-07-03'},
            'strategy_version_ids':[v1,v2],'diagnostics':True,
            'evaluate_screening':True,'continue_on_independent_failure':True,
        }
        eid=create(store,config)
        with pytest.raises(Pending,match='TEST_SCREENING_RESPONSE_LOST'):
            Engine(store,http).run(eid)
        interrupted=store.load(eid)
        assert interrupted['state']=='running'
        assert interrupted['steps']['ingest']['state']=='succeeded'
        assert interrupted['steps']['publish']['state']=='succeeded'
        assert interrupted['steps']['explorer/0/screen']['state']=='submitted'

        complete=Engine(store,http).run(eid)
        assert complete['state']=='complete'
        assert complete['resolved']['publication_unchanged'] is True
        revision=complete['resolved']['market_revision']
        assert revision==complete['resolved']['expected_parent_revision']
        assert complete['steps']['ingest']['envelope']['payload']['mode']=='refresh'
        assert complete['steps']['publish']['envelope']['payload']['expected_parent_revision']==revision
        assert {v['semantics_version'] for v in complete['resolved']['strategies'].values()}=={'explorer-1','explorer-2'}
        for index in (0,1):
            signal=complete['steps'][f'explorer/{index}/signals']
            screen=complete['steps'][f'explorer/{index}/screen']
            evaluation=complete['steps'][f'explorer/{index}/A']
            assert signal['state']==screen['state']==evaluation['state']=='succeeded'
            assert signal['envelope']['payload']['market_revision']==revision
            assert signal['envelope']['payload']['instrument_ids']==complete['resolved']['instrument_ids']
            assert signal['attempt']==screen['attempt']==evaluation['attempt']==1
        frozen=copy.deepcopy(complete)
        assert Engine(store,http).run(eid)==frozen
    finally:
        http.http.close(); store.db.close()
