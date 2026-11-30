import os
from uuid import uuid4
from .domain import Fault,digest
from psycopg import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

def db():
    return connect(os.environ['MARKET_DATABASE_URL'],row_factory=dict_row,options='-c search_path=market_private,pg_catalog',connect_timeout=5)

def submit(operation,request_id,key,payload):
    h=digest(payload); rid=uuid4()
    with db() as c:
        inserted=c.execute("INSERT INTO jobs(run_id,operation,idempotency_key,request_id,canonical_payload,request_hash,status) VALUES(%s,%s,%s,%s,%s,%s,'pending') ON CONFLICT(operation,idempotency_key) DO NOTHING RETURNING run_id",(rid,operation,key,request_id,Jsonb(payload),h)).fetchone()
        row=c.execute('SELECT * FROM jobs WHERE operation=%s AND idempotency_key=%s',(operation,key)).fetchone()
        if row['request_hash']!=h: raise Fault('IDEMPOTENCY_CONFLICT','Key already used with different payload',409)
        return row,bool(inserted)

def finish(c,rid,ids,summary,warnings):
    c.execute("UPDATE jobs SET status='succeeded',finished_at=now(),result_ids=%s,summary=%s,warnings=%s WHERE run_id=%s",(Jsonb(ids),Jsonb(summary),Jsonb(warnings),rid))

def persist_stage(c,rid,source,bars,scopes,report):
    qid=uuid4(); c.execute('INSERT INTO quality_reports VALUES(%s,%s,%s)',(qid,rid,Jsonb(report)))
    c.execute('INSERT INTO ingest_runs(run_id,quality_report_id,source,scopes,structural_errors) VALUES(%s,%s,%s,%s,%s)',(rid,qid,source,Jsonb(scopes),report['rejected']))
    with c.cursor() as cur:
        cur.executemany('INSERT INTO staged_bars VALUES(%s,%s,%s,%s)',[(rid,b['stable_key'],b['date'],Jsonb(b)) for b in bars])
    finish(c,rid,{'ingest_run_id':str(rid),'quality_report_id':str(qid)},report,['STRUCTURAL_ERRORS'] if report['rejected'] else [])

def publish(c,rid,payload):
    parent=c.execute('SELECT revision FROM revision_head WHERE singleton FOR UPDATE').fetchone()['revision']
    if parent!=payload['expected_parent_revision']: raise Fault('STALE_PARENT','Parent revision changed',409)
    runs=payload['ingest_run_ids']; scopes={}; bars={}; partial=False
    for run in runs:
        ing=c.execute("SELECT i.* FROM ingest_runs i JOIN jobs j USING(run_id) WHERE run_id=%s AND status='succeeded'",(run,)).fetchone()
        if not ing: raise Fault('MISSING_INGEST','Validated ingest not found',404)
        partial |= bool(ing['structural_errors'])
        for k,s in ing['scopes'].items():
            if k in scopes:
                old=scopes[k]
                if any(old[x]!=s[x] for x in ('ticker','source','price_basis','exchange')): raise Fault('MIXED_SERIES','Incompatible series',409)
                s=dict(s,start=min(old['start'],s['start']),end=max(old['end'],s['end']),sessions={**old['sessions'],**s['sessions']})
            scopes[k]=s
        for row in c.execute('SELECT row_data FROM staged_bars WHERE run_id=%s',(run,)):
            b=row['row_data']; key=(b['stable_key'],b['date'])
            if key in bars and bars[key][0]!=b: raise Fault('CONFLICTING_DUPLICATE','Conflicting staged bars',409)
            bars[key]=(b,run)
    if partial and not payload['allow_partial']: raise Fault('STRUCTURAL_ERRORS','Strict publication refused',409)
    if not bars: raise Fault('NO_DATA','No clean bars to publish',409)
    changed=[]; new_scopes=[]; new_sessions={}; ids={}
    for k,s in scopes.items():
        row=c.execute('SELECT instrument_id FROM instruments WHERE stable_key=%s',(k,)).fetchone()
        if row:
            i=row['instrument_id']; ids[k]=i
            existing=c.execute('SELECT DISTINCT source,price_basis FROM bar_revisions WHERE instrument_id=%s AND valid_to_rev IS NULL',(i,)).fetchall()
            if any(x['source']!=s['source'] or x['price_basis']!=s['price_basis'] for x in existing): raise Fault('MIXED_SERIES','Source or basis switch refused',409)
            meta=c.execute('SELECT ticker FROM instrument_revisions WHERE instrument_id=%s AND valid_to_rev IS NULL',(i,)).fetchone()
            if meta['ticker']!=s['ticker']: raise Fault('IDENTITY_REVIEW_REQUIRED','Ticker change requires reviewed mapping',409)
            cov=c.execute('SELECT start_date,end_date FROM coverage WHERE revision=%s AND instrument_id=%s',(parent,i)).fetchone()
            if cov and (s['start']<str(cov['start_date']) or s['end']>str(cov['end_date'])): new_scopes.append(k)
        else: new_scopes.append(k)
        for d,times in s['sessions'].items():
            old=c.execute('SELECT open_at,close_at FROM session_revisions WHERE exchange=%s AND session_date=%s AND valid_to_rev IS NULL',(s['exchange'],d)).fetchone()
            if not old: new_sessions[(s['exchange'],d)]=times
            elif tuple(old[x].isoformat() for x in ('open_at','close_at'))!=tuple(times): raise Fault('CALENDAR_CHANGE','Calendar correction requires review',409)
    for (k,d),(b,run) in bars.items():
        old=c.execute('SELECT record_hash FROM bar_revisions WHERE instrument_id=%s AND session_date=%s AND valid_to_rev IS NULL',(ids.get(k),d)).fetchone()
        if not old or old['record_hash']!=b['record_hash']: changed.append((k,d,b,run))
    qid=uuid4(); report={'changed_bars':len(changed),'partial':partial}; c.execute('INSERT INTO quality_reports VALUES(%s,%s,%s)',(qid,rid,Jsonb(report)))
    warnings=['PARTIAL_PUBLICATION'] if partial else []
    if not changed and not new_scopes and not new_sessions and not partial:
        finish(c,rid,{'market_revision':parent,'quality_report_id':str(qid)},report,warnings); return
    rev=(parent or 0)+1; provenance={'ingest_run_ids':runs,'publication_run_id':str(rid),'retrospective':True}
    c.execute('INSERT INTO dataset_revisions(revision,parent_revision,manifest_hash,quality_status,coverage,provenance) VALUES(%s,%s,%s,%s,%s,%s)',(rev,parent,digest([parent,provenance,sorted(b['record_hash'] for _,_,b,_ in changed)]),'partial' if partial else 'published',Jsonb({}),Jsonb(provenance)))
    for k,s in scopes.items():
        if k not in ids:
            i=c.execute('INSERT INTO instruments(stable_key) VALUES(%s) RETURNING instrument_id',(k,)).fetchone()['instrument_id']; ids[k]=i
            c.execute("INSERT INTO instrument_revisions(instrument_id,ticker,exchange,currency,instrument_type,valid_from_rev) VALUES(%s,%s,%s,'USD','equity',%s)",(i,s['ticker'],s['exchange'],rev))
    for (ex,d),(op,cl) in new_sessions.items(): c.execute('INSERT INTO session_revisions(exchange,session_date,open_at,close_at,valid_from_rev) VALUES(%s,%s,%s,%s,%s)',(ex,d,op,cl,rev))
    for k,d,b,run in changed:
        i=ids[k]; c.execute('UPDATE bar_revisions SET valid_to_rev=%s WHERE instrument_id=%s AND session_date=%s AND valid_to_rev IS NULL',(rev,i,d))
        c.execute('INSERT INTO bar_revisions(instrument_id,session_date,open,high,low,close,volume,price_basis,source,record_hash,ingest_run_id,valid_from_rev) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(i,d,*[b[x] for x in ('open','high','low','close','volume','price_basis','source','record_hash')],run,rev))
    # Copy small coverage summaries, not historical bar arrays.
    if parent is not None:
        c.execute('INSERT INTO coverage SELECT %s,instrument_id,start_date,end_date,expected_count,present_count,missing_count,action_coverage,action_coverage_start,action_coverage_end,price_basis,source,calendar_status,warnings FROM coverage WHERE revision=%s AND NOT(instrument_id=ANY(%s))',(rev,parent,list(ids.values())))
    from .domain import sessions
    for k,s in scopes.items():
        i=ids[k]; old=c.execute('SELECT start_date,end_date FROM coverage WHERE revision=%s AND instrument_id=%s',(parent,i)).fetchone()
        start=min(s['start'],str(old['start_date'])) if old else s['start']; end=max(s['end'],str(old['end_date'])) if old else s['end']
        cal=sessions(s['exchange'],start,end); expected=len(cal)
        for d,(op,cl) in cal.items(): c.execute('INSERT INTO session_revisions(exchange,session_date,open_at,close_at,valid_from_rev) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(s['exchange'],d,op,cl,rev))
        present=c.execute('SELECT count(*) AS n FROM bar_revisions WHERE instrument_id=%s AND session_date BETWEEN %s AND %s AND valid_to_rev IS NULL',(i,start,end)).fetchone()['n']
        verified=s['source']=='fixture' and s['price_basis']=='raw_verified' and start>='2024-07-01' and end<='2024-07-03' and present==expected and s['ticker']=='GOLD'
        c.execute('INSERT INTO coverage VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(rev,i,start,end,expected,present,expected-present,'verified' if verified else 'unknown',start if verified else None,end if verified else None,s['price_basis'],s['source'],'verified',Jsonb(['UNKNOWN_LIFECYCLE']+(['MISSING_SESSIONS'] if present<expected else []))))
    totals=c.execute('SELECT count(*) AS instruments,coalesce(sum(missing_count),0)::bigint AS missing FROM coverage WHERE revision=%s',(rev,)).fetchone()
    c.execute('UPDATE dataset_revisions SET coverage=%s,quality_status=%s WHERE revision=%s',(Jsonb(totals),'partial' if partial or totals['missing'] else 'published',rev))
    c.execute('UPDATE revision_head SET revision=%s WHERE singleton',(rev,))
    finish(c,rid,{'market_revision':rev,'quality_report_id':str(qid)},report,warnings)
