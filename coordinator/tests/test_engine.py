import copy
from contextlib import nullcontext
from uuid import uuid4
import pytest
from coordinator.engine import Engine,validate,Pending

class Memory:
    def __init__(self,c):
        self.id=str(uuid4()); self.m={'config':validate(c),'resolved':{},'steps':{},'state':'pending'}; self.rev=7
    def lock(self,eid): return nullcontext()
    def load(self,eid): return copy.deepcopy(self.m)
    def save(self,eid,m): self.m=copy.deepcopy(m)
    def head(self): return self.rev
    def dataset(self,r): return {'revision':r}
    def strategy(self,s): return {'strategy_version_id':s,'semantics_version':'explorer-1'}
    def session(self,*args): pass
class Fake:
    def __init__(self): self.jobs={}; self.posts=[]; self.lose=False; self.fail=False
    def metadata(self,s): return {'version':{'build':'fake'},'capabilities':{'semantics_versions':['explorer-1']}}
    def lookup(self,s,o,k): return self.jobs.get(k)
    def submit(self,s,o,e):
        k=e['idempotency_key']; self.posts.append(e)
        result={'signals':'signal_run_id','screenings':'screening_run_id','screening-evaluations':'evaluation_run_id'}[o]
        status='failed' if self.fail and '/0/' in k and o=='signals' else 'succeeded'
        r={'run_id':str(uuid4()),'status':status,'result_ids':{result:str(uuid4())} if status=='succeeded' else {}}
        self.jobs[k]=r
        if self.lose: self.lose=False; raise Pending('lost')
        return r
    def poll(self,s,r): return next(v for v in self.jobs.values() if v['run_id']==r)
    def wait(self,s): pass

def config(): return {'mode':'batch_screen','market_revision':'head_at_submission','as_of':'2026-11-27','instrument_ids':[3,1,3],'strategy_version_ids':[str(uuid4()),str(uuid4())],'evaluate_screening':True}

def test_batch():
    s=Memory(config()); f=Fake(); m=Engine(s,f).run(s.id)
    assert m['state']=='complete' and len(f.posts)==6
    assert [p['payload']['market_revision'] for p in f.posts if 'market_revision' in p['payload']]==[7,7]
    assert m['resolved']['instrument_ids']==[1,3]
    Engine(s,f).run(s.id); assert len(f.posts)==6

def test_lost_response_and_pinned_revision():
    s=Memory(config()); f=Fake(); f.lose=True
    with pytest.raises(Pending): Engine(s,f).run(s.id)
    s.rev=8
    assert Engine(s,f).run(s.id)['state']=='complete'
    assert len(f.posts)==6 and s.m['resolved']['market_revision']==7

def test_independent_failure_retry():
    s=Memory(config()); f=Fake(); f.fail=True
    assert Engine(s,f).run(s.id)['state']=='partial'
    count=len(f.posts); Engine(s,f).run(s.id); assert len(f.posts)==count
    f.fail=False; assert Engine(s,f,True).run(s.id)['state']=='complete'
    assert s.m['steps']['explorer/0/signals']['attempt']==2

def test_invalid():
    c=config(); c['strategy_version_ids']*=2
    with pytest.raises(ValueError): validate(c)
