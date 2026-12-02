#!/usr/bin/env python3
"""Local, opt-in v0.3 UAT harness. Python 3.12 stdlib; Docker stack required."""
import argparse, csv, json, math, os, re, subprocess, sys, time, uuid
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

BASE = {'market':8001,'signal':8002,'evaluation':8004,'backtest':8003}
PROJECT = 'metastock-quant-engine-v03-uat'
DEFAULT_SMOKE = 'BRK-B,UBER,RBLX'
DEFAULT_SCREEN = 'BRK-B,UBER,RBLX,SNAP,NET,SNOW,CVNA,PINS,TWLO,SPOT,RDDT,CAVA'
# Candidate symbols only; the provider validates current exchange, identity and actions.
STOP_CODES = {'PROVIDER_AUTH','PROVIDER_RATE_LIMIT','PROVIDER_TRANSIENT','PROVIDER_FAILURE','DATABASE_UNAVAILABLE','STALE_PARENT','INTERNAL_ERROR','WORKER_LOST'}
OPENER = build_opener(ProxyHandler({}))

class Refused(Exception):
    def __init__(self, code, detail):
        self.code = code; super().__init__(f'{code}: {detail}')

class Uncertain(Exception): pass

def dump(path, data):
    path.write_text(json.dumps(data, indent=2, default=str, allow_nan=False)+'\n', encoding='utf-8')

def rows_csv(path, rows, columns=None):
    cols = columns or list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w', newline='', encoding='utf-8-sig') as f:
        if not cols: return
        w=csv.DictWriter(f, fieldnames=cols, extrasaction='ignore'); w.writeheader()
        for r in rows:
            w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()})

def symbols(s):
    out=list(dict.fromkeys(x.strip().upper() for x in s.split(',') if x.strip()))
    if not 1<=len(out)<=20 or any(not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,19}',x) for x in out):
        raise ValueError('Supply 1–20 comma-separated candidate tickers.')
    return out

def field(x): return {'field':x}
def lit(x): return {'literal':x}
def call(name,*args): return {'call':name,'args':list(args)}

def strategies():
    c,h,l=map(field,['close','high','low'])
    sma50=call('sma',c,lit(50)); sma200=call('sma',c,lit(200)); rsi=call('rsi',c,lit(14)); adx=call('adx',h,l,c,lit(14))
    indicators={'close':c,'sma20':call('sma',c,lit(20)), 'sma50':sma50,'sma200':sma200,'ema20':call('ema',c,lit(20)), 'rsi14':rsi,'atr14':call('atr',h,l,c,lit(14)), 'adx14':adx}
    for n in ('macd_line','macd_signal','macd_hist'):
        indicators[n]=call(n,c,lit(12),lit(26),lit(9))
    def strategy(name,entry,outputs,version='explorer-2'):
        return dict(name='UAT-'+name,semantics_version=version,entry=entry,exit=None,outputs=outputs)
    return [strategy('indicator-audit',call('gt',c,lit(0)),indicators),
            strategy('oversold',call('lt',rsi,lit(30)),{'rsi14':rsi},'explorer-1'),
            strategy('uptrend',call('gt',c,sma50),{'close':c,'sma50':sma50},'explorer-1'),
            strategy('golden-cross',call('cross_above',sma50,sma200),{'sma50':sma50,'sma200':sma200},'explorer-1'),
            strategy('strong-trend',call('gt',adx,lit(25)),{'adx14':adx}),
            strategy('recent-recovery',call('recent_event',call('cross_above',rsi,lit(30)),lit(5)),{'rsi14':rsi}),
            strategy('combined',call('and',call('lt',rsi,lit(40)),call('gt',adx,lit(25))),{'rsi14':rsi,'adx14':adx})]

SQL_HELPER='''import sys,json,os,psycopg
from psycopg.rows import dict_row
p=json.load(sys.stdin)
with psycopg.connect(os.environ[p['env']],row_factory=dict_row) as c:
 c.read_only=True
 rows=c.execute(p['sql'],p['params']).fetchall()
 print(json.dumps(rows,default=str,allow_nan=False))
'''
CAL_HELPER='''import sys,json
from datetime import datetime,timezone,timedelta,date
from market_data.domain import sessions
p=json.load(sys.stdin); now=datetime.now(timezone.utc); today=now.date()
end=p['end'] or str(today)
endday=date.fromisoformat(end)
if endday>today: raise ValueError('Future date')
days=list(sessions('XNYS',str(endday-timedelta(days=1500)),end,now))
if p['end'] and (not days or days[-1]!=end): raise ValueError('Explicit as-of must be a completed NYSE session')
if len(days)<p['count']: raise ValueError('Insufficient calendar sessions')
print(json.dumps(days[-p['count']:]))
'''

class Harness:
    def __init__(self,args):
        self.args=args; self.repo=Path(args.repo).resolve()
        if not (self.repo/'compose.yaml').is_file(): raise ValueError('Run from repository root or pass --repo.')
        self.out=(self.repo/args.out).resolve()/ (datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]); self.out.mkdir(parents=True)
        self.jobs=0; self.report={'mode':args.mode,'started_utc':datetime.now(timezone.utc).isoformat(),'project':args.project,'accepted':[], 'refused':[], 'notes':['Yahoo bars are unverified; no S3 or Pack C submitted.']}
        self.save()
    def save(self): dump(self.out/'report.json',self.report)
    def docker(self, *argv, inp=None, timeout=120, check=True):
        result=subprocess.run(['docker','compose','--project-name',self.args.project,*argv],cwd=self.repo,input=inp,text=True,encoding='utf-8',errors='replace',capture_output=True,timeout=timeout)
        if check and result.returncode: raise RuntimeError(f'Docker command failed ({result.returncode}): {result.stderr[-2000:]}')
        return result
    def api(self, svc, path, payload=None, missing=False):
        url=f'http://127.0.0.1:{BASE[svc]}'+path
        req=Request(url,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='GET' if payload is None else 'POST')
        try:
            with OPENER.open(req,timeout=25) as response: return json.load(response)
        except HTTPError as e:
            raw=e.read().decode(errors='replace')
            if missing and e.code==404:return None
            try: detail=json.loads(raw); err=detail.get('error') or {}; code=err.get('code',f'HTTP_{e.code}')
            except (ValueError,AttributeError): code=f'HTTP_{e.code}'
            raise Refused(code,raw[:1800]) from None
        except (URLError,TimeoutError,OSError) as e: raise Uncertain(f'{svc} {path}: {e}; inspect saved envelope/run ID before retry') from None
    def submit(self,svc,op,payload):
        self.jobs+=1; label=f'{self.jobs:03d}-{svc}-{op}'; key='uat-'+str(uuid.uuid4()); body={'request_id':str(uuid.uuid4()),'idempotency_key':key,'payload':payload}
        dump(self.out/(label+'-request.json'),body)
        response=self.api(svc,'/v1/'+op,body); rid=response['run_id']; dump(self.out/(label+'-response.json'),response)
        deadline=time.monotonic()+self.args.timeout
        while time.monotonic()<deadline:
            state=self.api(svc,'/v1/runs/'+rid)
            if state['status'] in ('failed','succeeded'):
                dump(self.out/(label+'-terminal.json'),state)
                if state['status']=='failed':
                    err=state.get('error') or {}; raise Refused(err.get('code','JOB_FAILED'),err.get('message','see terminal JSON'))
                return state
            time.sleep(.5)
        raise Uncertain(f'{svc} {op} run {rid} timed out; do not blindly retry')
    def preflight(self):
        # Verify this Compose project's published port; avoid hitting another running stack.
        for svc,container in [('market','market-data'),('signal','signal'),('evaluation','evaluation'),('backtest','backtest-api')]:
            port=self.docker('port',container,'8000').stdout.strip()
            if port!=f'127.0.0.1:{BASE[svc]}':raise RuntimeError(f'Expected isolated {container} at 127.0.0.1:{BASE[svc]}, got {port!r}')
            self.api(svc,'/health/ready')
        cap=self.api('market','/v1/capabilities'); sig=self.api('signal','/v1/capabilities')
        self.report['capabilities']={'market':cap,'signal':sig}; self.save()
        if 'yahoo' not in cap['providers'] or cap.get('refresh') is not True:raise RuntimeError('Yahoo/refresh not enabled; start with -EnableYahoo on current v03 branch')
        if 'explorer-2' not in sig['semantics_versions']:raise RuntimeError('Explorer 2 not available')
    def calendar(self,count,end):
        return json.loads(self.docker('exec','-T','market-data','python','-c',CAL_HELPER,inp=json.dumps({'count':count,'end':end})).stdout)
    def query(self,svc,sql,params):
        env={'signal':'SIGNAL_DATABASE_URL','evaluation':'EVALUATION_DATABASE_URL','market-data':'MARKET_DATABASE_URL'}[svc]
        return json.loads(self.docker('exec','-T',svc,'python','-c',SQL_HELPER,inp=json.dumps({'env':env,'sql':sql,'params':params})).stdout)
    def head(self):
        h=self.api('market','/v1/datasets/head',missing=True);return None if h is None else h['revision']
    def ingest(self,tickers,days):
        for t in tickers:
            try:
                parent=self.head(); print(f'Ingest {t} {days[0]}–{days[-1]}',flush=True)
                ing=self.submit('market','ingestions',dict(provider='yahoo',tickers=[t],mode='backfill',start_date=days[0],end_date=days[-1]))
                pub=self.submit('market','publications',dict(ingest_run_ids=[ing['result_ids']['ingest_run_id']],expected_parent_revision=parent,allow_partial=False))
                self.report['accepted'].append(t); self.report.setdefault('publications',[]).append({'ticker':t,'revision':pub['result_ids']['market_revision'],'summary':pub.get('summary'),'warnings':pub.get('warnings')})
                print('  accepted',flush=True)
            except Refused as e:
                self.report['refused'].append({'ticker':t,'code':e.code,'detail':str(e)}); print('  refused:',e.code,flush=True)
                self.save()
                if e.code in STOP_CODES or e.code.startswith('HTTP_5'):raise
            self.save()
        if not self.report['accepted']:raise RuntimeError('No candidate accepted. Read refusal reasons in report.json; do not bypass restrictions.')
        return self.head()
    def market_export(self,revision,tickers,days):
        ids={}
        for t in tickers:
            items=self.api('market','/v1/instruments?'+urlencode({'revision':revision,'ticker':t}))['items']
            if len(items)!=1:raise RuntimeError(f'Expected one published identity for {t}')
            ids[items[0]['instrument_id']]=t
        i=list(ids)
        rows=self.query('market-data','SELECT instrument_id,session_date,open,high,low,close,volume,price_basis,source FROM market_read.daily_ohlcv_v1 WHERE instrument_id=ANY(%s) AND valid_from_rev<=%s AND (valid_to_rev IS NULL OR %s<valid_to_rev) AND session_date BETWEEN %s AND %s ORDER BY instrument_id,session_date',[i,revision,revision,days[0],days[-1]])
        cov=self.query('market-data','SELECT * FROM market_read.coverage_v1 WHERE revision=%s AND instrument_id=ANY(%s) ORDER BY instrument_id',[revision,i])
        for r in rows+cov:r['ticker']=ids[r['instrument_id']]
        rows_csv(self.out/'bars.csv',rows);rows_csv(self.out/'coverage.csv',cov)
        for t in tickers:
            actual=[r['session_date'] for r in rows if r['ticker']==t]
            if actual!=days:raise RuntimeError(f'{t} published session grid does not match requested sessions; inspect bars.csv')
        self.report.update(market_revision=revision,as_of=days[-1],start_date=days[0],session_count=len(days),bar_count=len(rows));self.save()
        return ids
    def coordinator(self,config):
        path=self.out/'batch-config.json';dump(path,config)
        # Mount only the config directory read-only; uses the existing runtime role in Compose.
        res=self.docker('run','--rm','-T','--no-deps','--build','-v',str(self.out)+':/uat:ro','coordinator','--deadline',str(self.args.timeout),'batch-screen','--config','/uat/'+path.name,timeout=self.args.timeout+240,check=False)
        (self.out/'coordinator.stdout.txt').write_text(res.stdout,encoding='utf-8');(self.out/'coordinator.stderr.txt').write_text(res.stderr,encoding='utf-8')
        try: manifest=json.loads(res.stdout.strip().splitlines()[-1])
        except (ValueError,IndexError):raise RuntimeError('Coordinator did not return JSON; inspect logs') from None
        dump(self.out/'coordinator-manifest.json',manifest);self.report['coordinator_state']=manifest.get('state');self.report['experiment_id']=manifest.get('experiment_id'); self.save()
        if res.returncode!=0 or manifest.get('state')!='complete':raise RuntimeError('Coordinator did not complete; inspect manifest and resume existing experiment where appropriate')
        return manifest
    def run_screen(self,revision,ids,days,versions=None,refresh=False):
        if versions is None:
            versions=[]
            for s in strategies():
                r=self.submit('signal','strategies',s);versions.append({'name':s['name'],'strategy_version_id':r['result_ids']['strategy_version_id']})
        self.report['strategies']=versions; self.save()
        config=dict(mode='batch_screen',submission_id=str(uuid.uuid4()),tickers=list(ids.values()),as_of=days[-1],strategy_version_ids=[v['strategy_version_id'] for v in versions],evaluate_screening=True,continue_on_independent_failure=True)
        if refresh:config['refresh']=dict(provider='yahoo',tickers=list(ids.values()),mode='refresh',end_date=days[-1])
        else:config['market_revision']=revision
        m=self.coordinator(config); rev=m['resolved']['market_revision']; actual_ids=m['resolved']['instrument_ids']
        if set(actual_ids)!=set(ids):raise RuntimeError('Coordinator universe changed unexpectedly')
        if not refresh and rev!=revision:raise RuntimeError('Pinned revision mismatch')
        self.report['market_revision']=rev;self.report['publication_unchanged']=m['resolved'].get('publication_unchanged');self.save()
        if refresh:self.market_export(rev,list(ids.values()),days)
        screens=[];metrics=[]
        for j,v in enumerate(versions):
            prefix=f'explorer/{j}';steps=m['steps'];sig=steps[prefix+'/signals'];scr=steps[prefix+'/screen'];ev=steps[prefix+'/A']
            if sig['envelope']['payload']['market_revision']!=rev:raise RuntimeError('Signal revision mismatch')
            sr=scr['result_ids']['screening_run_id'];er=ev['result_ids']['evaluation_run_id']
            rows=self.query('signal','SELECT instrument_id,as_of,status,outputs,reason,sort_rank FROM signal_read.screening_results_v1 WHERE screening_run_id=%s ORDER BY sort_rank',[sr])
            if {r['instrument_id'] for r in rows}!=set(ids) or len(rows)!=len(ids):raise RuntimeError('Screen row count/universe mismatch')
            for r in rows:
                out=r.pop('outputs') or {};screens.append({'explorer':v['name'],'ticker':ids[r['instrument_id']],'revision':rev,**r,**out})
            for r in self.query('evaluation','SELECT scope_key,metric_name,horizon_sessions,value,unit,sample_count,status,reason FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s ORDER BY scope_key,metric_name,horizon_sessions',[er]):metrics.append({'explorer':v['name'],**r})
        rows_csv(self.out/'screening.csv',screens);rows_csv(self.out/'pack-a.csv',metrics)
        # Historical outputs of audit strategy for independent comparison, without exposing private tables.
        audit=self.submit('signal','signals',dict(strategy_version_id=versions[0]['strategy_version_id'],market_revision=rev,instrument_ids=list(ids),start_date=days[0],end_date=days[-1],diagnostics=False))
        values=self.query('signal','SELECT instrument_id,session_date,data_status,reason,outputs FROM signal_read.signals_v1 WHERE signal_run_id=%s ORDER BY instrument_id,session_date',[audit['result_ids']['signal_run_id']])
        flattened=[]
        for r in values:
            out=r.pop('outputs') or {};flattened.append({'ticker':ids[r['instrument_id']],**r,**out})
        rows_csv(self.out/'indicators.csv',flattened)
        self.report['screen_counts']={v['name']:{s:sum(r['explorer']==v['name'] and r['status']==s for r in screens) for s in ['passed','rejected','unavailable']} for v in versions}
        self.report['indicator_audit_rows']=len(flattened);self.save()
    def run(self):
        self.preflight(); a=self.args
        if a.mode=='refresh':
            prev=json.loads(Path(a.previous).read_text(encoding='utf-8')); tickers=prev['accepted'];versions=prev['strategies']; prior_rev=prev['market_revision']
            if prev.get('project')!=a.project:raise ValueError('Previous report belongs to another Compose project')
            if prev.get('status')!='completed_for_review':raise ValueError('Previous screen run did not complete')
            days=self.calendar(prev['session_count'],a.as_of); ids={}
            for t in tickers:
                items=self.api('market','/v1/instruments?'+urlencode({'revision':prior_rev,'ticker':t}))['items']
                if len(items)!=1:raise RuntimeError('Previous revision missing expected instrument')
                ids[items[0]['instrument_id']]=t
            self.report['accepted']=tickers; self.report['prior_revision']=prior_rev; self.run_screen(prior_rev,ids,days,versions,True)
        else:
            tickers=symbols(a.tickers or (DEFAULT_SMOKE if a.mode=='smoke' else DEFAULT_SCREEN));days=self.calendar(a.sessions or (30 if a.mode=='smoke' else 300),a.as_of)
            self.report.update(requested=tickers,requested_sessions=days);self.save()
            revision=self.ingest(tickers,days);ids=self.market_export(revision,self.report['accepted'],days)
            if a.mode=='screen':self.run_screen(revision,ids,days)
        self.report['status']='completed_for_review'; self.report['finished_utc']=datetime.now(timezone.utc).isoformat();self.save()
        print(f'Artifacts: {self.out}\nAccepted {len(self.report["accepted"])}; refused {len(self.report["refused"])}. Manual reference comparison still required.')
        return 0

def compare(a):
    def load(path):
        with open(path,encoding='utf-8-sig',newline='') as f:
            rd=csv.DictReader(f); data={}
            if not {'ticker','session_date',*a.columns.split(',')}<=set(rd.fieldnames or []):raise ValueError(f'{path}: missing ticker/session_date/requested columns')
            for r in rd:
                k=(r['ticker'].strip().upper(),date.fromisoformat(r['session_date']).isoformat())
                if k in data:raise ValueError(f'{path}: duplicate key {k}')
                data[k]=r
            return data
    actual,ref=load(a.actual),load(a.reference); cols=a.columns.split(','); issues=[]; checked=0; both_blank=0
    for key in sorted(set(actual)|set(ref)):
        if key not in actual or key not in ref:
            issues.append(dict(ticker=key[0],session_date=key[1],column='*',actual='',reference='',reason='missing_actual' if key not in actual else 'missing_reference'));continue
        for col in cols:
            x,y=actual[key][col].strip(),ref[key][col].strip()
            if not x and not y:both_blank+=1;continue
            checked+=1
            try:
                xf,yf=float(x),float(y);ok=math.isfinite(xf) and math.isfinite(yf) and (xf==yf if col=='volume' else math.isclose(xf,yf,rel_tol=a.rtol,abs_tol=a.atol))
            except ValueError:ok=False
            if not ok:issues.append(dict(ticker=key[0],session_date=key[1],column=col,actual=x,reference=y,reason='mismatch_or_missing'))
    out=Path(a.diff); rows_csv(out,issues,['ticker','session_date','column','actual','reference','reason'])
    print(f'Numeric cells compared: {checked}; both blank: {both_blank}; differences/missing keys: {len(issues)}; details: {out}')
    return 1 if issues or not checked else 0

def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='mode',required=True)
    for mode in ('smoke','screen','refresh'):
        s=sub.add_parser(mode);s.add_argument('--repo',default='.');s.add_argument('--project',default=PROJECT);s.add_argument('--out',default='uat-results');s.add_argument('--as-of',help='Completed NYSE session YYYY-MM-DD (default latest completed)');s.add_argument('--timeout',type=int,default=300);s.add_argument('--allow-online',action='store_true',help='Confirm you are authorised to request/store Yahoo data for this test')
        if mode=='refresh':s.add_argument('--previous',required=True,help='report.json from successful screen run')
        else:s.add_argument('--tickers');s.add_argument('--sessions',type=int)
    s=sub.add_parser('compare');s.add_argument('--actual',required=True);s.add_argument('--reference',required=True);s.add_argument('--columns',default='open,high,low,close,volume');s.add_argument('--atol',type=float,default=1e-6);s.add_argument('--rtol',type=float,default=1e-6);s.add_argument('--diff',default='comparison-differences.csv')
    a=p.parse_args();h=None
    try:
        if a.mode=='compare':return compare(a)
        if not a.allow_online:p.error('Real-provider calls require --allow-online after checking applicable permissions.')
        if not 1<=a.timeout<=3600:p.error('--timeout must be 1–3600')
        if a.mode!='refresh' and a.sessions is not None and not (1<=a.sessions<=756):p.error('--sessions must be 1–756')
        h=Harness(a);return h.run()
    except (Exception,KeyboardInterrupt) as e:
        if h:h.report.update(status='stopped',error=str(e));h.save();print('Artifacts:',h.out,file=sys.stderr)
        print('STOP:',e,file=sys.stderr);return 2

if __name__=='__main__':sys.exit(main())
