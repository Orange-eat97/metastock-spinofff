from datetime import datetime,timezone
import pytest
from market_data.domain import bar, identity, sessions, Fault, safe_file
from market_data.staging import stage
from market_data.providers import FIXTURE,V03_FIXTURE,V03_DATES,TRUSTED_V03_FIXTURES

def test_calendar():
    s=sessions('XNYS','2024-07-01','2024-07-05',datetime(2024,7,6,tzinfo=timezone.utc))
    assert '2024-07-04' not in s
    assert s['2024-07-03'][1]=='2024-07-03T17:00:00+00:00'
    assert not sessions('XNYS','2024-07-05','2024-07-05',datetime(2024,7,5,19,tzinfo=timezone.utc))

def test_duplicates_and_quality():
    b,s,q=stage(FIXTURE+FIXTURE,'XNYS','fixture','raw_verified')
    assert len(b)==3 and q['rejected']==0
    b,s,q=stage(FIXTURE+[dict(FIXTURE[0],close=11)],'XNYS','fixture','raw_verified')
    assert len(b)==2 and q['reasons']['CONFLICTING_DUPLICATE']==1
    b,s,q=stage([FIXTURE[0],FIXTURE[2]],'XNYS','fixture','raw_verified')
    assert q['missing']==1

@pytest.mark.parametrize('patch',[{'high':1},{'volume':'1.1'},{'close':'NaN'},{'date':'2024-07-04'}])
def test_invalid(patch):
    r=dict(FIXTURE[0],**patch)
    with pytest.raises(Fault): bar(r,identity(r,'XNYS','fixture'),'fixture','raw_verified',{'2024-07-01':None})

def test_path(tmp_path):
    (tmp_path/'ok.csv').write_text('x')
    assert safe_file(tmp_path,'ok.csv').name=='ok.csv'
    with pytest.raises(Fault): safe_file(tmp_path,'../bad.csv')

def test_expanded_fixture_is_separate_and_deterministic():
    assert len(FIXTURE)==3 and {r['ticker'] for r in FIXTURE}=={'GOLD'}
    assert len(V03_DATES)==20 and '2024-07-04' not in V03_DATES
    counts={ticker:sum(r['ticker']==ticker for r in V03_FIXTURE) for ticker in {r['ticker'] for r in V03_FIXTURE}}
    assert counts=={'V03PASS':20,'V03REJECT':20,'V03ZERO':20,'V03UNKNOWN':20,'V03GAP':19}
    assert TRUSTED_V03_FIXTURES=={'V03PASS','V03REJECT','V03ZERO','V03GAP'}
