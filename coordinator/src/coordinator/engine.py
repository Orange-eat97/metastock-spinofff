"""Contract v0.2 orchestration. Storage and HTTP are injected for testing."""
import hashlib
import json
import time
from datetime import date
from uuid import UUID, uuid4, uuid5

LIMIT = 65536


def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(v):
    return hashlib.sha256(canonical(v).encode()).hexdigest()


class Pending(Exception):
    pass


class Failed(Exception):
    pass


def validate(c):
    c = json.loads(canonical(c))
    mode = c.get('mode')
    common = {'mode', 'submission_id', 'parent_experiment_id'}
    universe = {'market_revision', 'instrument_ids', 'tickers', 'refresh', 'import_config'}
    dates = {'start_date', 'end_date'}
    metrics = {'metric_set_version'}
    allowed = {
        'import_fixture': {'import_config', 'expected_parent_revision'},
        'refresh': {'refresh', 'expected_parent_revision'},
        'register': {'strategy'},
        'screen': universe | {'strategy_version_id', 'as_of', 'diagnostics', 'evaluate_screening'} | metrics,
        'batch_screen': universe | {'strategy_version_ids', 'as_of', 'diagnostics', 'evaluate_screening', 'continue_on_independent_failure'} | metrics,
        'backtest': dates | {'signal_run_id', 'market_revision', 'execution', 'evaluate_backtest'} | metrics,
        'forward': dates | {'signal_run_id', 'market_revision', 'horizons', 'baseline'} | metrics,
        'research': universe | dates | {'strategy', 'strategy_version_id', 'signal_run_id', 'as_of', 'diagnostics', 'packs', 'execution', 'horizons', 'baseline'} | metrics,
    }
    if mode not in allowed or set(c) - allowed[mode] - common:
        raise ValueError('unknown mode or fields')
    for k in ('submission_id', 'parent_experiment_id', 'signal_run_id', 'strategy_version_id'):
        if k in c: c[k] = str(UUID(c[k]))
    for k in ('start_date', 'end_date', 'as_of'):
        if k in c: c[k] = date.fromisoformat(c[k]).isoformat()
    if mode in ('research', 'backtest', 'forward'):
        if not c.get('start_date') or not c.get('end_date') or c['start_date'] > c['end_date']:
            raise ValueError('ordered dates required')
    if mode in ('backtest', 'forward') and not c.get('signal_run_id'):
        raise ValueError('signal_run_id required')
    if mode in ('screen', 'batch_screen') and not c.get('as_of'):
        raise ValueError('as_of required')
    if mode == 'screen' and not c.get('strategy_version_id'):
        raise ValueError('strategy_version_id required')
    if mode == 'batch_screen':
        ids = [str(UUID(x)) for x in c.get('strategy_version_ids', [])]
        if not 1 <= len(ids) <= 50 or len(ids) != len(set(ids)):
            raise ValueError('1–50 distinct Explorer versions required')
        c['strategy_version_ids'] = ids
    if mode == 'research':
        if sum(bool(c.get(k)) for k in ('strategy', 'strategy_version_id', 'signal_run_id')) != 1:
            raise ValueError('exactly one strategy or existing signal run required')
        packs = c.get('packs', [])
        if not packs or len(set(packs)) != len(packs) or not set(packs) <= {'A','B','C'}:
            raise ValueError('choose distinct A/B/C packs')
        if 'A' in packs and not c['start_date'] <= c.get('as_of','') <= c['end_date']:
            raise ValueError('as_of must be within requested dates')
    if mode in ('screen','batch_screen','research') and not c.get('signal_run_id'):
        if bool(c.get('instrument_ids')) == bool(c.get('tickers')):
            raise ValueError('exactly one universe required')
        if not (c.get('market_revision') or c.get('refresh') or c.get('import_config')):
            raise ValueError('explicit revision or head_at_submission required')
    if c.get('refresh') and c.get('import_config'):
        raise ValueError('choose import or refresh')
    if c.get('signal_run_id') and any(c.get(k) for k in ('refresh','import_config','instrument_ids','tickers')):
        raise ValueError('existing signals pin universe and data')
    rev = c.get('market_revision')
    if rev is not None and rev != 'head_at_submission' and (type(rev) is not int or rev <= 0):
        raise ValueError('invalid revision')
    if (c.get('refresh') or c.get('import_config')) and isinstance(rev,int):
        raise ValueError('cannot publish and pin an existing revision')
    if c.get('signal_run_id') and rev == 'head_at_submission':
        raise ValueError('existing signal cannot use latest head')
    for k in ('instrument_ids','tickers'):
        if k in c:
            if not isinstance(c[k],list) or not c[k] or any((type(x) is not int or x <= 0) if k=='instrument_ids' else (not isinstance(x,str) or not x.strip()) for x in c[k]):
                raise ValueError('invalid universe')
            c[k] = sorted(set(c[k]))
    if c.get('metric_set_version','metrics-1') != 'metrics-1':
        raise ValueError('unsupported metric version')
    if 'horizons' in c:
        h = c['horizons']
        if not 1 <= len(h) <= 10 or any(type(x) is not int or not 1<=x<=252 for x in h) or len(set(h))!=len(h):
            raise ValueError('invalid horizons')
    for m,k in [('refresh','refresh'),('import_fixture','import_config'),('register','strategy')]:
        if mode == m and not isinstance(c.get(k),dict): raise ValueError(k+' required')
    if c.get('import_config'):
        fixture = c['import_config']
        allowed_fixture = {'provider','tickers','start_date','end_date','mode'}
        if set(fixture) - allowed_fixture or fixture.get('provider') != 'fixture':
            raise ValueError('import_config must use the trusted built-in fixture provider')
        if fixture.get('tickers') != ['GOLD']:
            raise ValueError('golden-v1 fixture must request GOLD')
        if fixture.get('start_date') != '2024-07-01' or fixture.get('end_date') != '2024-07-03':
            raise ValueError('golden-v1 fixture date range is fixed')
        if fixture.get('mode','backfill') != 'backfill':
            raise ValueError('golden-v1 fixture uses backfill mode')
    if len(canonical(c).encode()) > LIMIT: raise ValueError('config exceeds 64 KiB')
    return c


class Engine:
    def __init__(self, store, client, retry_failed=False):
        self.store, self.client, self.retry_failed = store, client, retry_failed

    def run(self, eid):
        with self.store.lock(eid):
            self.eid = eid
            self.m = self.store.load(eid)
            self.c = self.m['config']
            if self.m['state'] == 'complete': return self.m
            self.m['state'] = 'running'
            self.save()
            try:
                self.workflow()
                states = [s['state'] for s in self.m['steps'].values()]
                self.m['state'] = 'partial' if self.m.get('branch_errors') or any(s in ('failed','blocked') for s in states) else 'complete'
            except Pending:
                self.m['state'] = 'running'
                self.save()
                raise
            except Failed as exc:
                self.m['state'] = 'failed'
                self.m['error'] = str(exc)
            self.save()
            return self.m

    def save(self): self.store.save(self.eid,self.m)

    def step(self,key,service,operation,payload,result_key,deps=()):
        steps = self.m['steps']
        s = steps.setdefault(key, {'state':'pending','attempt':1,'service':service,'operation':operation,'dependencies':list(deps)})
        if any(steps.get(d,{}).get('state')!='succeeded' for d in deps):
            s['state']='blocked'; self.save(); raise Failed('DEPENDENCY_FAILED')
        if s['state']=='succeeded': return s['result_ids'][result_key]
        if s['state']=='failed':
            if not self.retry_failed: raise Failed('TERMINAL_FAILURE_REQUIRES_EXPLICIT_RETRY')
            s['attempt']+=1
            for k in ('envelope','run_id','result_ids','error','warnings','summary','metadata'): s.pop(k,None)
            s['state']='pending'
        if 'envelope' not in s:
            idem=f'{self.eid}/{key}/{s["attempt"]}'
            s['envelope']={'request_id':str(uuid5(UUID(self.eid),idem)), 'idempotency_key':idem,'payload':payload}
            s['request_hash']=digest(payload)
            s['state']='submitted'
            self.save()
        elif s['request_hash']!=digest(payload):
            raise Failed('FROZEN_PAYLOAD_MISMATCH')
        try:
            if 'metadata' not in s:
                s['metadata']=self.client.metadata(service); self.save()
            if s.get('run_id'):
                r=self.client.poll(service,s['run_id'])
            else:
                r=self.client.lookup(service,operation,s['envelope']['idempotency_key'])
                if r is None: r=self.client.submit(service,operation,s['envelope'])
            delay=.1
            while True:
                status=r.get('status')
                if status not in ('pending','running','succeeded','failed') or not r.get('run_id'):
                    raise Pending('INVALID_JOB_RESPONSE')
                rid=str(UUID(r['run_id']))
                if s.get('run_id') and s['run_id']!=rid: raise Pending('RUN_ID_CHANGED')
                s.update(run_id=rid,result_ids=r.get('result_ids',{}),warnings=r.get('warnings',[]),summary=r.get('summary',{}),error=r.get('error'))
                if status=='succeeded' and result_key not in s['result_ids']:
                    self.save(); raise Pending('RESULT_ID_MISSING')
                s['state']='running' if status in ('pending','running') else status
                self.save()
                if status=='succeeded': return s['result_ids'][result_key]
                if status=='failed': raise Failed('REMOTE_JOB_FAILED')
                self.client.wait(delay); delay=min(delay*2,2)
                r=self.client.poll(service,rid)
        except Failed as exc:
            s['state']='failed'
            if not s.get('error'): s['error']={'code':str(exc)}
            self.save(); raise

    def pin(self):
        c,m=self.c,self.m
        resolved=m['resolved']
        if c.get('signal_run_id'):
            sig=self.store.signal(c['signal_run_id'])
            rev=sig['market_revision']
            if c.get('market_revision',rev)!=rev or not sig['start_date']<=c['start_date']<=c['end_date']<=sig['end_date']:
                raise Failed('INCOMPATIBLE_SIGNAL_MANIFEST')
            resolved.update(market_revision=rev,instrument_ids=sig['universe'],strategy_version_id=sig['strategy_version_id'])
        if 'market_revision' not in resolved:
            if c.get('refresh') or c.get('import_config'):
                if 'expected_parent_revision' not in resolved:
                    resolved['expected_parent_revision']=c.get('expected_parent_revision',self.store.head()); self.save()
                op='ingestions'
                ingest=self.step('ingest','market',op,c.get('refresh') or c['import_config'],'ingest_run_id')
                resolved['market_revision']=self.step('publish','market','publications',{'ingest_run_ids':[ingest],'expected_parent_revision':resolved['expected_parent_revision'],'allow_partial':False},'market_revision',('ingest',))
            else:
                rev=c.get('market_revision')
                resolved['market_revision']=self.store.head() if rev=='head_at_submission' else rev
            self.save()
        rev=resolved['market_revision']
        if rev is None: raise Failed('NO_PUBLISHED_DATASET')
        resolved['dataset']=self.store.dataset(rev)
        self.save()
        if c['mode'] in ('refresh','import_fixture'): return
        if 'instrument_ids' not in resolved:
            resolved['instrument_ids']=c.get('instrument_ids') or self.store.resolve_tickers(rev,c['tickers'])
            self.save()
        if c.get('as_of'): self.store.session(rev,resolved['instrument_ids'],c['as_of'])

    def workflow(self):
        c=self.c; mode=c['mode']; resolved=self.m['resolved']
        if mode=='register':
            self.step('register','signal','strategies',c['strategy'],'strategy_version_id'); return
        self.pin()
        if mode in ('refresh','import_fixture'): return
        rev=resolved['market_revision']; ids=resolved['instrument_ids']
        start=c.get('start_date',c.get('as_of')); end=c.get('end_date',c.get('as_of'))
        versions=c.get('strategy_version_ids') or [c.get('strategy_version_id') or resolved.get('strategy_version_id')]
        if c.get('strategy'):
            versions=[self.step('register','signal','strategies',c['strategy'],'strategy_version_id')]
        success=0; errors=[]
        for i,version in enumerate(versions):
            prefix=f'explorer/{i}'
            try:
                resolved.setdefault('strategies',{})[version]=self.store.strategy(version); self.save()
                sig=c.get('signal_run_id') or self.step(prefix+'/signals','signal','signals',{'strategy_version_id':version,'market_revision':rev,'instrument_ids':ids,'start_date':start,'end_date':end,'diagnostics':c.get('diagnostics',False)},'signal_run_id')
            except Failed as exc:
                errors.append(str(exc)); self.m.setdefault('branch_errors',{})[prefix]=str(exc); self.save()
                if not c.get('continue_on_independent_failure',True): raise
                continue
            packs=c.get('packs',[])
            metric=c.get('metric_set_version','metrics-1')
            actions=[]
            if mode in ('screen','batch_screen') or 'A' in packs:
                def screening():
                    screen=self.step(prefix+'/screen','signal','screenings',{'signal_run_id':sig,'as_of':c['as_of']},'screening_run_id')
                    if c.get('evaluate_screening') or 'A' in packs:
                        self.step(prefix+'/A','evaluation','screening-evaluations',{'screening_run_id':screen,'metric_set_version':metric},'evaluation_run_id',(prefix+'/screen',))
                actions.append(screening)
            if mode=='backtest' or 'B' in packs:
                def backtest():
                    bt=self.step(prefix+'/backtest','backtest','backtests',{'signal_run_id':sig,'market_revision':rev,'start_date':start,'end_date':end,'execution':c.get('execution',{})},'backtest_run_id')
                    if c.get('evaluate_backtest') or 'B' in packs:
                        self.step(prefix+'/B','evaluation','backtest-evaluations',{'backtest_run_id':bt,'metric_set_version':metric},'evaluation_run_id',(prefix+'/backtest',))
                actions.append(backtest)
            if mode=='forward' or 'C' in packs:
                actions.append(lambda: self.step(prefix+'/C','evaluation','forward-evaluations',{'signal_run_id':sig,'metric_set_version':metric,'start_date':start,'end_date':end,'horizons':c.get('horizons',[1,5,10,20]),'baseline':c.get('baseline',False)},'evaluation_run_id'))
            for action in actions:
                try: action(); success+=1
                except Failed as exc:
                    errors.append(str(exc))
                    if not c.get('continue_on_independent_failure',True): raise
        if errors and not success: raise Failed('ALL_REQUESTED_BRANCHES_FAILED')
        if errors: self.m.setdefault('branch_errors',{})['partial'] = errors
        else: self.m.pop('branch_errors',None); self.m.pop('error',None)
