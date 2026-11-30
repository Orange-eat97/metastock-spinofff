import json
import time
from contextlib import contextmanager
from uuid import uuid4
import httpx
from .engine import canonical, digest, LIMIT, Pending, Failed, EXPLORER_VERSIONS

class HTTP:
    def __init__(self, urls, seconds=60, transport=None):
        self.urls=urls; self.deadline=time.monotonic()+seconds
        self.http=httpx.Client(transport=transport,trust_env=False,follow_redirects=False)
    def remaining(self):
        n=self.deadline-time.monotonic()
        if n<=0: raise Pending('DEADLINE_EXPIRED')
        return n
    def wait(self,n): time.sleep(min(n,self.remaining()))
    def request(self, service, method, path, body=None, params=None, missing=False):
        data=canonical(body).encode() if body is not None else None
        if data and len(data)>LIMIT: raise Failed('REQUEST_TOO_LARGE')
        try:
            with self.http.stream(method,self.urls[service].rstrip('/')+path,content=data,params=params,headers={'Content-Type':'application/json'},timeout=min(10,self.remaining())) as r:
                if r.status_code==404 and missing: return None
                if r.status_code>=500 or r.status_code in (408,429): raise Pending('SERVICE_UNAVAILABLE')
                if r.status_code not in (200,201,202): raise Failed('HTTP_'+str(r.status_code))
                raw=bytearray()
                for chunk in r.iter_bytes():
                    self.remaining(); raw.extend(chunk)
                    if len(raw)>LIMIT: raise Pending('RESPONSE_TOO_LARGE')
                try:
                    value=json.loads(raw); canonical(value)
                    if not isinstance(value,dict): raise ValueError()
                    return value
                except (ValueError,TypeError): raise Pending('INVALID_RESPONSE') from None
        except httpx.TransportError: raise Pending('TRANSPORT_UNCERTAIN') from None
    def metadata(self,s): return {'version':self.request(s,'GET','/v1/version'),'capabilities':self.request(s,'GET','/v1/capabilities')}
    def lookup(self,s,op,key): return self.request(s,'GET','/v1/runs/by-key',params={'operation':op,'idempotency_key':key},missing=True)
    def submit(self,s,op,envelope): return self.request(s,'POST','/v1/'+op,body=envelope)
    def poll(self,s,rid): return self.request(s,'GET','/v1/runs/'+rid)

class Postgres:
    def __init__(self,dsn):
        import psycopg
        from psycopg.rows import dict_row
        from psycopg.types.json import Jsonb
        self.db=psycopg.connect(dsn,autocommit=True,row_factory=dict_row,connect_timeout=5,options='-c statement_timeout=5000')
        self.json=Jsonb
    def create(self,c):
        # A caller may supply a new submission UUID to intentionally repeat an identical config.
        eid=str(uuid4()); key=digest(c)
        m={'experiment_id':eid,'config':c,'resolved':{},'steps':{},'state':'pending','build':'0.2.0'}
        with self.db.transaction():
            self.db.execute('INSERT INTO research_private.experiments(id,config_hash,config,manifest) VALUES (%s,%s,%s,%s) ON CONFLICT(config_hash) DO NOTHING',(eid,key,self.json(c),self.json(m)))
            return str(self.db.execute('SELECT id FROM research_private.experiments WHERE config_hash=%s',(key,)).fetchone()['id'])
    @contextmanager
    def lock(self,eid):
        if not self.db.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS locked',(eid,)).fetchone()['locked']: raise Pending('EXPERIMENT_LOCKED')
        try: yield
        finally: self.db.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))',(eid,))
    def load(self,eid):
        row=self.db.execute('SELECT manifest FROM research_private.experiments WHERE id=%s',(eid,)).fetchone()
        if not row: raise Failed('EXPERIMENT_NOT_FOUND')
        return row['manifest']
    def save(self,eid,m):
        with self.db.transaction():
            self.db.execute('UPDATE research_private.experiments SET manifest=%s,updated_at=now() WHERE id=%s',(self.json(m),eid))
            self.db.execute('INSERT INTO research_private.attempt_events(experiment_id,snapshot) VALUES (%s,%s)',(eid,self.json(m)))
    def one(self,sql,args,code):
        row=self.db.execute(sql,args).fetchone()
        if not row: raise Failed(code)
        return json.loads(json.dumps(row,default=str,allow_nan=False))
    def head(self): return self.db.execute('SELECT max(revision) AS revision FROM market_read.published_datasets_v1').fetchone()['revision']
    def dataset(self,rev): return self.one('SELECT revision,manifest_hash,quality_status,coverage,provenance FROM market_read.published_datasets_v1 WHERE revision=%s',(rev,),'DATASET_NOT_FOUND')
    def strategy(self,sid):
        row=self.one('SELECT strategy_version_id,strategy_hash,semantics_version FROM signal_read.strategy_versions_v1 WHERE strategy_version_id=%s',(sid,),'STRATEGY_NOT_FOUND')
        if row['semantics_version'] not in EXPLORER_VERSIONS: raise Failed('UNSUPPORTED_SEMANTICS')
        return row
    def signal(self,sid): return self.one('SELECT signal_run_id,strategy_version_id,market_revision,universe,start_date,end_date,semantics_version,config_hash FROM signal_read.signal_runs_v1 WHERE signal_run_id=%s',(sid,),'SIGNAL_NOT_FOUND')
    def resolve_tickers(self,rev,tickers):
        ids=[]
        for ticker in tickers:
            rows=self.db.execute('SELECT instrument_id FROM market_read.instruments_v1 WHERE ticker=%s AND valid_from_rev<=%s AND (valid_to_rev IS NULL OR %s<valid_to_rev) LIMIT 2',(ticker,rev,rev)).fetchall()
            if len(rows)!=1: raise Failed('TICKER_MISSING_OR_AMBIGUOUS')
            ids.append(rows[0]['instrument_id'])
        return sorted(set(ids))
    def session(self,rev,ids,as_of):
        n=self.db.execute('''SELECT count(DISTINCT i.instrument_id) AS n FROM market_read.instruments_v1 i JOIN market_read.sessions_v1 s ON i.exchange=s.exchange AND s.session_date=%s WHERE i.instrument_id=ANY(%s) AND i.valid_from_rev<=%s AND (i.valid_to_rev IS NULL OR %s<i.valid_to_rev) AND s.valid_from_rev<=%s AND (s.valid_to_rev IS NULL OR %s<s.valid_to_rev) AND s.close_at<=now()''',(as_of,ids,rev,rev,rev,rev)).fetchone()['n']
        if n!=len(ids): raise Failed('INVALID_AS_OF')
