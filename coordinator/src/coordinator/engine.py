"""Contract v0.2 orchestration. Storage and HTTP are injected for testing."""
import hashlib
import json
import time
from datetime import date
from uuid import UUID, uuid4, uuid5

LIMIT = 65536
EXPLORER_VERSIONS = {'explorer-1', 'explorer-2'}
RESEARCH_MODES = ('strict', 'price_series')
ACTION_POLICIES = ('refuse', 'allow_reported')


def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(v):
    return hashlib.sha256(canonical(v).encode()).hexdigest()


class Pending(Exception):
    pass


class Failed(Exception):
    pass


def validate_refresh(payload):
    """Validate the control plane only; S1 resolves dates, identity and coverage."""
    allowed = {'provider', 'tickers', 'start_date', 'end_date', 'mode', 'action_policy'}
    if not isinstance(payload, dict) or set(payload) - allowed:
        raise ValueError('refresh must be an S1 ingestion object')
    provider = payload.get('provider')
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError('refresh provider required')
    if 'action_policy' in payload:
        policy = payload['action_policy']
        if policy not in ACTION_POLICIES:
            raise ValueError('invalid action_policy')
        if policy == 'allow_reported' and provider != 'yahoo':
            raise ValueError('allow_reported requires Yahoo')
    tickers = payload.get('tickers')
    if (not isinstance(tickers, list) or not tickers or
            any(not isinstance(t, str) or not t.strip() for t in tickers)):
        raise ValueError('refresh requires explicit tickers')
    payload['tickers'] = sorted(set(tickers))
    payload.setdefault('mode', 'refresh')
    if payload['mode'] not in ('refresh', 'backfill', 'repair'):
        raise ValueError('invalid ingestion mode')
    for key in ('start_date', 'end_date'):
        if payload.get(key) is not None:
            if not isinstance(payload[key], str):
                raise ValueError('refresh dates must be ISO dates')
            payload[key] = date.fromisoformat(payload[key]).isoformat()
    start, end = payload.get('start_date'), payload.get('end_date')
    if start and end and start > end:
        raise ValueError('refresh dates out of order')
    if payload['mode'] == 'repair' and not (start and end):
        raise ValueError('repair requires explicit dates')


def validate_research_mode(config):
    """Omission is strict; do not add new default fields to legacy hashes."""
    policy = config.get('research_mode', 'strict')
    if policy not in RESEARCH_MODES:
        raise ValueError('invalid research_mode')
    execution = config.get('execution', {})
    if not isinstance(execution, dict):
        raise ValueError('execution must be an object')
    if 'research_mode' in execution:
        if execution['research_mode'] not in RESEARCH_MODES or execution['research_mode'] != policy:
            raise ValueError('execution.research_mode conflicts with top-level research_mode')
    if policy == 'price_series' and config['mode'] == 'research' and not {'B', 'C'}.intersection(config.get('packs', [])):
        raise ValueError('research_mode requires Pack B or C')
    if 'research_mode' in execution and config['mode'] == 'research' and 'B' not in config.get('packs', []):
        raise ValueError('execution.research_mode requires Pack B')
    # Explicit strict is canonically identical to omission for new requests.
    if policy == 'strict':
        config.pop('research_mode', None)
        execution.pop('research_mode', None)


def execution_payload(config):
    payload = dict(config.get('execution', {}))
    if config.get('research_mode') == 'price_series':
        payload['research_mode'] = 'price_series'
    return payload


def forward_policy(config):
    return {'research_mode': 'price_series'} if config.get('research_mode') == 'price_series' else {}


def require_advertised(values, value, error):
    if not isinstance(values, list):
        raise Pending('INVALID_CAPABILITIES')
    if value not in values:
        raise Failed(error)


def check_capabilities(metadata, service, operation, payload, semantics=None):
    """Check only advertised features, not AST or financial semantics."""
    caps = metadata.get('capabilities', {})
    if not isinstance(caps, dict):
        raise Pending('INVALID_CAPABILITIES')
    if service == 'market' and operation == 'ingestions' and payload.get('mode') == 'refresh':
        if caps.get('refresh') is not True:
            raise Failed('REFRESH_UNAVAILABLE')
        providers = caps.get('providers', [])
        if not isinstance(providers, list):
            raise Pending('INVALID_CAPABILITIES')
        if payload['provider'] not in providers:
            raise Failed('UNSUPPORTED_PROVIDER')
    if service == 'market' and operation == 'ingestions' and 'action_policy' in payload:
        # Only Yahoo advertises the new opt-in; other providers retain refusal.
        if payload.get('provider') == 'yahoo':
            require_advertised(caps.get('providers', []), 'yahoo', 'UNSUPPORTED_PROVIDER')
            limits = caps.get('provider_limits', {})
            if not isinstance(limits, dict) or not isinstance(limits.get('yahoo', {}), dict):
                raise Pending('INVALID_CAPABILITIES')
            require_advertised(limits.get('yahoo', {}).get('action_policies', []),
                               payload['action_policy'], 'UNSUPPORTED_ACTION_POLICY')
    if service == 'backtest' and operation == 'backtests':
        if payload.get('execution', {}).get('research_mode') == 'price_series':
            require_advertised(caps.get('research_modes', []), 'price_series', 'UNSUPPORTED_RESEARCH_MODE')
    if service == 'evaluation' and operation == 'forward-evaluations':
        if payload.get('research_mode') == 'price_series':
            require_advertised(caps.get('research_modes', []), 'price_series', 'UNSUPPORTED_RESEARCH_MODE')
    if service == 'signal' and operation in ('strategies', 'signals'):
        version = semantics or payload.get('semantics_version', 'explorer-1')
        versions = caps.get('semantics_versions', [])
        if not isinstance(versions, list):
            raise Pending('INVALID_CAPABILITIES')
        if version not in versions:
            raise Failed('UNSUPPORTED_SEMANTICS')


def retryable_failure(error):
    """Explicit retries only; deterministic input/conflict failures need a new experiment."""
    code = str((error or {}).get('code') or '')
    return not (code.startswith(('HTTP_4', 'INVALID_', 'UNSUPPORTED_')) or code.endswith(('_NOT_FOUND', '_RECONCILIATION_REQUIRED')) or code in {
        'STALE_PARENT', 'IDEMPOTENCY_CONFLICT', 'REFRESH_UNAVAILABLE',
        'MIXED_SERIES', 'IDENTITY_REVIEW_REQUIRED', 'CALENDAR_CHANGE',
        'STRUCTURAL_ERRORS', 'CONFLICTING_DUPLICATE', 'MISSING_INGEST',
        'FROZEN_PAYLOAD_MISMATCH', 'REQUEST_TOO_LARGE', 'UNKNOWN_PROVIDER',
        'NO_DATA', 'INVALID_RANGE', 'PROVIDER_UNAVAILABLE', 'PROVIDER_SCHEMA',
        'ACTION_RECONCILIATION_REQUIRED',
    })


def validate(c):
    c = json.loads(canonical(c))
    if not isinstance(c, dict): raise ValueError('config must be an object')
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
        'backtest': dates | {'signal_run_id', 'market_revision', 'execution', 'evaluate_backtest', 'research_mode'} | metrics,
        'forward': dates | {'signal_run_id', 'market_revision', 'horizons', 'baseline', 'research_mode'} | metrics,
        'research': universe | dates | {'strategy', 'strategy_version_id', 'signal_run_id', 'as_of', 'diagnostics', 'packs', 'execution', 'horizons', 'baseline', 'research_mode'} | metrics,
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
    if 'refresh' in c and 'import_config' in c:
        raise ValueError('choose import or refresh')
    if c.get('signal_run_id') and any(c.get(k) for k in ('refresh','import_config','instrument_ids','tickers')):
        raise ValueError('existing signals pin universe and data')
    rev = c.get('market_revision')
    if rev is not None and rev != 'head_at_submission' and (type(rev) is not int or rev <= 0):
        raise ValueError('invalid revision')
    if ('refresh' in c or 'import_config' in c) and isinstance(rev,int):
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
    if mode in ('backtest', 'forward', 'research'):
        validate_research_mode(c)
    if 'refresh' in c:
        validate_refresh(c['refresh'])
    if 'expected_parent_revision' in c:
        parent = c['expected_parent_revision']
        if parent is not None and (type(parent) is not int or parent <= 0):
            raise ValueError('invalid expected parent revision')
    if 'import_config' in c:
        if not isinstance(c['import_config'], dict):
            raise ValueError('import_config must be an object')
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

    def step(self,key,service,operation,payload,result_key,deps=(),semantics=None):
        steps = self.m['steps']
        s = steps.setdefault(key, {'state':'pending','attempt':1,'service':service,'operation':operation,'dependencies':list(deps)})
        if s['state']=='succeeded': return s['result_ids'][result_key]
        if any(steps.get(d,{}).get('state')!='succeeded' for d in deps):
            s.update(state='blocked',error={'code':'DEPENDENCY_FAILED'}); self.save(); raise Failed('DEPENDENCY_FAILED')
        if s['state']=='failed':
            if not retryable_failure(s.get('error')):
                raise Failed((s.get('error') or {}).get('code', 'NONRETRYABLE_FAILURE'))
            if not self.retry_failed: raise Failed('TERMINAL_FAILURE_REQUIRES_EXPLICIT_RETRY')
            if 'request_hash' in s and s['request_hash'] != digest(payload):
                raise Failed('FROZEN_PAYLOAD_MISMATCH')
            s['attempt']+=1
            for k in ('envelope','run_id','result_ids','error','warnings','summary','metadata'): s.pop(k,None)
            s['state']='pending'
        if 'envelope' not in s:
            idem=f'{self.eid}/{key}/{s["attempt"]}'
            s['envelope']={'request_id':str(uuid5(UUID(self.eid),idem)), 'idempotency_key':idem,'payload':payload}
            s['request_hash']=digest(payload)
            s['state']='submitted'
            s.pop('error',None)
            self.save()
        elif s['request_hash']!=digest(payload):
            raise Failed('FROZEN_PAYLOAD_MISMATCH')
        try:
            had_metadata = 'metadata' in s
            if not had_metadata:
                s['metadata']=self.client.metadata(service); self.save()
            if s.get('run_id'):
                r=self.client.poll(service,s['run_id'])
            else:
                r=self.client.lookup(service,operation,s['envelope']['idempotency_key'])
                if r is None:
                    # A missing key is the only case where we may submit anew.
                    # Recheck current capabilities if a prior submission was uncertain.
                    if had_metadata:
                        s['metadata']=self.client.metadata(service); self.save()
                    check_capabilities(s['metadata'], service, operation, payload, semantics)
                    r=self.client.submit(service,operation,s['envelope'])
            delay=.1
            while True:
                status=r.get('status')
                if status not in ('pending','running','succeeded','failed') or not r.get('run_id'):
                    raise Pending('INVALID_JOB_RESPONSE')
                try:
                    rid=str(UUID(r['run_id']))
                except (ValueError, TypeError, AttributeError):
                    raise Pending('INVALID_JOB_RESPONSE') from None
                if s.get('run_id') and s['run_id']!=rid: raise Pending('RUN_ID_CHANGED')
                # New policy workflows need producer counts/semantics, including
                # terminal POST responses whose compact envelope omits summary.
                # Persist the accepted ID before requesting details; a lost GET
                # recovers by ID without a new submission.
                explicit_policy = (self.c.get('research_mode') == 'price_series' or
                                   'action_policy' in self.c.get('refresh', {}))
                if explicit_policy and status in ('succeeded', 'failed') and 'summary' not in r:
                    s.update(run_id=rid, state='running'); self.save()
                    r=self.client.poll(service,rid)
                    if 'summary' not in r:
                        raise Pending('RESULT_SUMMARY_MISSING')
                    continue
                s.update(run_id=rid,result_ids=r.get('result_ids',{}),warnings=r.get('warnings',[]),summary=r.get('summary',{}),error=r.get('error'))
                if status=='succeeded' and result_key not in s['result_ids']:
                    self.save(); raise Pending('RESULT_ID_MISSING')
                if status=='succeeded' and result_key=='market_revision':
                    revision=s['result_ids'][result_key]
                    if type(revision) is not int or revision <= 0:
                        self.save(); raise Pending('INVALID_MARKET_REVISION')
                s['state']='running' if status in ('pending','running') else status
                self.save()
                if status=='succeeded': return s['result_ids'][result_key]
                if status=='failed':
                    raise Failed((s.get('error') or {}).get('code') or 'REMOTE_JOB_FAILED')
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
                    resolved['expected_parent_revision']=(c['expected_parent_revision'] if 'expected_parent_revision' in c else self.store.head()); self.save()
                op='ingestions'
                ingest=self.step('ingest','market',op,c.get('refresh') or c['import_config'],'ingest_run_id')
                resolved['market_revision']=self.step('publish','market','publications',{'ingest_run_ids':[ingest],'expected_parent_revision':resolved['expected_parent_revision'],'allow_partial':False},'market_revision',('ingest',))
                resolved['publication_unchanged'] = resolved['market_revision'] == resolved['expected_parent_revision']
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

    def plan_branch(self, prefix, mode, packs, existing_signal):
        """Record requested dependent steps without submitting anything."""
        steps = self.m['steps']
        def plan(suffix, service, operation, deps=()):
            key = prefix + '/' + suffix
            steps.setdefault(key, {'state':'pending','attempt':1,'service':service,
                                   'operation':operation,'dependencies':list(deps)})
        sig = () if existing_signal else (prefix + '/signals',)
        if not existing_signal:
            plan('signals', 'signal', 'signals')
        if mode in ('screen', 'batch_screen') or 'A' in packs:
            plan('screen', 'signal', 'screenings', sig)
            if self.c.get('evaluate_screening') or 'A' in packs:
                plan('A', 'evaluation', 'screening-evaluations', (prefix + '/screen',))
        if mode == 'backtest' or 'B' in packs:
            plan('backtest', 'backtest', 'backtests', sig)
            if self.c.get('evaluate_backtest') or 'B' in packs:
                plan('B', 'evaluation', 'backtest-evaluations', (prefix + '/backtest',))
        if mode == 'forward' or 'C' in packs:
            plan('C', 'evaluation', 'forward-evaluations', sig)
        self.save()

    def block_descendants(self, prefix):
        """Only unsubmitted descendants may be blocked; preserve completed artifacts."""
        steps = self.m['steps']
        changed = True
        while changed:
            changed = False
            for key, step in steps.items():
                if (key.startswith(prefix + '/') and step['state'] == 'pending' and
                        any(steps[d]['state'] in ('failed', 'blocked')
                            for d in step['dependencies'])):
                    step.update(state='blocked', error={'code':'DEPENDENCY_FAILED'})
                    changed = True
        self.save()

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
            self.m.get('branch_errors', {}).pop(prefix, None)
            packs=c.get('packs',[])
            self.plan_branch(prefix, mode, packs, bool(c.get('signal_run_id')))
            sig_deps=() if c.get('signal_run_id') else (prefix+'/signals',)
            try:
                strategy=self.store.strategy(version)
                if strategy['semantics_version'] not in EXPLORER_VERSIONS:
                    raise Failed('UNSUPPORTED_SEMANTICS')
                resolved.setdefault('strategies',{})[version]=strategy; self.save()
                sig=c.get('signal_run_id') or self.step(prefix+'/signals','signal','signals',{'strategy_version_id':version,'market_revision':rev,'instrument_ids':ids,'start_date':start,'end_date':end,'diagnostics':c.get('diagnostics',False)},'signal_run_id',semantics=strategy['semantics_version'])
            except Failed as exc:
                errors.append(str(exc)); self.m.setdefault('branch_errors',{})[prefix]=str(exc)
                sig_step=self.m['steps'].get(prefix+'/signals')
                if sig_step and sig_step['state']=='pending':
                    sig_step.update(state='blocked',error={'code':str(exc)})
                self.block_descendants(prefix)
                if not c.get('continue_on_independent_failure',True): raise
                continue
            metric=c.get('metric_set_version','metrics-1')
            actions=[]
            if mode in ('screen','batch_screen') or 'A' in packs:
                def screening():
                    screen=self.step(prefix+'/screen','signal','screenings',{'signal_run_id':sig,'as_of':c['as_of']},'screening_run_id',sig_deps)
                    if c.get('evaluate_screening') or 'A' in packs:
                        self.step(prefix+'/A','evaluation','screening-evaluations',{'screening_run_id':screen,'metric_set_version':metric},'evaluation_run_id',(prefix+'/screen',))
                actions.append(screening)
            if mode=='backtest' or 'B' in packs:
                def backtest():
                    bt=self.step(prefix+'/backtest','backtest','backtests',{'signal_run_id':sig,'market_revision':rev,'start_date':start,'end_date':end,'execution':execution_payload(c)},'backtest_run_id',sig_deps)
                    if c.get('evaluate_backtest') or 'B' in packs:
                        self.step(prefix+'/B','evaluation','backtest-evaluations',{'backtest_run_id':bt,'metric_set_version':metric},'evaluation_run_id',(prefix+'/backtest',))
                actions.append(backtest)
            if mode=='forward' or 'C' in packs:
                actions.append(lambda: self.step(prefix+'/C','evaluation','forward-evaluations',{'signal_run_id':sig,'metric_set_version':metric,'start_date':start,'end_date':end,'horizons':c.get('horizons',[1,5,10,20]),'baseline':c.get('baseline',False),**forward_policy(c)},'evaluation_run_id',sig_deps))
            for action in actions:
                try: action(); success+=1
                except Failed as exc:
                    errors.append(str(exc))
                    self.m.setdefault('branch_errors', {})[prefix]=str(exc)
                    self.block_descendants(prefix)
                    if not c.get('continue_on_independent_failure',True): raise
        if errors and not success: raise Failed('ALL_REQUESTED_BRANCHES_FAILED')
        if errors: self.m.setdefault('branch_errors',{})['partial'] = errors
        else: self.m.pop('branch_errors',None); self.m.pop('error',None)
