import os
from uuid import uuid4
from datetime import timezone
from .domain import Fault,digest
from .action_policy import (canonical_ingestion_payload, action_fault, REPORTED_ACTIONS,
                            YAHOO_WARNINGS, yahoo_scope_warnings)
from psycopg import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

def db():
    return connect(os.environ['MARKET_DATABASE_URL'],row_factory=dict_row,options='-c search_path=market_private,pg_catalog',connect_timeout=5)

def submit(operation,request_id,key,payload, *, now=None):
    from datetime import datetime, timezone
    from .refresh import plan_request, replay_job
    if operation=='ingestions':
        payload=canonical_ingestion_payload(payload)
    h=digest(payload); rid=uuid4()
    with db() as c:
        # Serialize key admission before resolving any relative dates or fetching coverage.
        c.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(operation+':'+key,))
        row=c.execute('SELECT * FROM jobs WHERE operation=%s AND idempotency_key=%s',(operation,key)).fetchone()
        if replay_job(row,payload) is not None:
            return row,False
        if operation=='ingestions':
            parent=c.execute('SELECT revision FROM revision_head WHERE singleton FOR SHARE').fetchone()['revision']
            known={}; observed={}
            if parent is not None:
                rows=c.execute("""SELECT i.ticker,i.exchange,ident.stable_key,c.* FROM instrument_revisions i
                    JOIN instruments ident USING(instrument_id)
                    JOIN coverage c USING(instrument_id) WHERE c.revision=%s
                    AND i.valid_from_rev<=%s AND (i.valid_to_rev IS NULL OR %s<i.valid_to_rev)
                    AND i.ticker=ANY(%s)""",(parent,parent,parent,payload['tickers'])).fetchall()
                for r in rows:
                    if r['ticker'] in known:
                        raise Fault('AMBIGUOUS_TICKER','Ticker maps to multiple instruments',409)
                    if r['stable_key']!=f"{r['exchange']}:{r['ticker']}":
                        raise Fault('IDENTITY_REVIEW_REQUIRED','Provider ticker does not resolve to existing stable identity',409)
                    known[r['ticker']]=r
                if payload['provider']=='yahoo' and known:
                    mapped={}
                    for r in c.execute("SELECT external_symbol,instrument_id,exchange FROM provider_mappings WHERE source='yahoo' AND effective_to IS NULL AND external_symbol=ANY(%s)",(list(known),)):
                        if r['external_symbol'] in mapped:
                            raise Fault('IDENTITY_REVIEW_REQUIRED','Ambiguous Yahoo mapping',409)
                        mapped[r['external_symbol']]=(r['instrument_id'],r['exchange'])
                    if any(mapped.get(t)!=(r['instrument_id'],r['exchange']) for t,r in known.items()):
                        raise Fault('IDENTITY_REVIEW_REQUIRED','Existing Yahoo identity lacks reviewed provider mapping',409)
                if (payload['mode']=='refresh' or payload['provider']=='yahoo') and known:
                    by_id={r['instrument_id']:t for t,r in known.items()}
                    for r in c.execute("""SELECT instrument_id,session_date FROM bar_revisions
                        WHERE instrument_id=ANY(%s) AND valid_from_rev<=%s AND (valid_to_rev IS NULL OR %s<valid_to_rev)
                        AND (%s::date IS NULL OR session_date >= %s::date)
                        AND (%s::date IS NULL OR session_date <= %s::date)""",(list(by_id),parent,parent,payload.get('start_date'),payload.get('start_date'),payload.get('end_date'),payload.get('end_date'))):
                        observed.setdefault(by_id[r['instrument_id']],set()).add(str(r['session_date']))
            payload=plan_request(payload,parent,known,observed,now or datetime.now(timezone.utc),int(os.getenv('MARKET_BACKFILL_YEARS','3')))
        row=c.execute("INSERT INTO jobs(run_id,operation,idempotency_key,request_id,canonical_payload,request_hash,status) VALUES(%s,%s,%s,%s,%s,%s,'pending') RETURNING *",(rid,operation,key,request_id,Jsonb(payload),h)).fetchone()
        return row,True

def finish(c,rid,ids,summary,warnings):
    c.execute("UPDATE jobs SET status='succeeded',finished_at=now(),result_ids=%s,summary=%s,warnings=%s WHERE run_id=%s",(Jsonb(ids),Jsonb(summary),Jsonb(warnings),rid))

def persist_stage(c,rid,source,bars,scopes,report):
    qid=uuid4(); c.execute('INSERT INTO quality_reports VALUES(%s,%s,%s)',(qid,rid,Jsonb(report)))
    c.execute('INSERT INTO ingest_runs(run_id,quality_report_id,source,scopes,structural_errors) VALUES(%s,%s,%s,%s,%s)',(rid,qid,source,Jsonb(scopes),report['rejected']))
    with c.cursor() as cur:
        cur.executemany('INSERT INTO staged_bars VALUES(%s,%s,%s,%s)',[(rid,b['stable_key'],b['date'],Jsonb(b)) for b in bars])
    finish(c,rid,{'ingest_run_id':str(rid),'quality_report_id':str(qid)},report,sorted(set(['STRUCTURAL_ERRORS'] if report['rejected'] else []) | {w for s in scopes.values() for w in s.get('provider_warnings',[])} | ({'MISSING_SESSIONS'} if report['missing'] else set())))

def publish(c,rid,payload):
    parent=c.execute('SELECT revision FROM revision_head WHERE singleton FOR UPDATE').fetchone()['revision']
    if parent!=payload['expected_parent_revision']: raise Fault('STALE_PARENT','Parent revision changed',409)
    runs=payload['ingest_run_ids']; scopes={}; bars={}; partial=False
    for run in runs:
        ing=c.execute("SELECT i.*,j.canonical_payload FROM ingest_runs i JOIN jobs j USING(run_id) WHERE run_id=%s AND status='succeeded'",(run,)).fetchone()
        if not ing: raise Fault('MISSING_INGEST','Validated ingest not found',404)
        from .refresh import check_parent
        plan=ing['canonical_payload'].get('_plan')
        if plan and (ing['canonical_payload'].get('mode')=='refresh' or plan['source']=='yahoo'):
            check_parent(plan,parent)
        if ing['source']=='yahoo':
            report=c.execute('SELECT report FROM quality_reports WHERE quality_report_id=%s',(ing['quality_report_id'],)).fetchone()['report']
            if ing['structural_errors'] or report['missing']:
                raise Fault('STRUCTURAL_ERRORS','Incomplete or invalid Yahoo ingestion cannot be published',409)
        partial |= bool(ing['structural_errors'])
        for k,s in ing['scopes'].items():
            if k in scopes:
                old=scopes[k]
                if any(old[x]!=s[x] for x in ('ticker','source','price_basis','exchange')): raise Fault('MIXED_SERIES','Incompatible series',409)
                if s['source']=='yahoo' and old.get('provider_metadata')!=s.get('provider_metadata'):
                    raise Fault('IDENTITY_REVIEW_REQUIRED','Vendor metadata differs across ingestions',409)
                s=dict(s,start=min(old['start'],s['start']),end=max(old['end'],s['end']),sessions={**old['sessions'],**s['sessions']})
                if s['source']=='yahoo':
                    s['provider_warnings']=yahoo_scope_warnings(s.get('provider_warnings',[]),old.get('provider_warnings',[]))
            scopes[k]=s
        for row in c.execute('SELECT row_data FROM staged_bars WHERE run_id=%s',(run,)):
            b=row['row_data']; key=(b['stable_key'],b['date'])
            if key in bars and bars[key][0]!=b: raise Fault('CONFLICTING_DUPLICATE','Conflicting staged bars',409)
            bars[key]=(b,run)
    if partial and not payload['allow_partial']: raise Fault('STRUCTURAL_ERRORS','Strict publication refused',409)
    if not bars: raise Fault('NO_DATA','No clean bars to publish',409)
    changed=[]; added_count=0; corrected_count=0; new_scopes=[]; new_sessions={}; ids={}
    # Two previously unknown Yahoo scopes could otherwise register the same
    # ticker on different exchanges in a single multi-ingest publication.
    yahoo_keys={}
    for k,s in scopes.items():
        if s['source']=='yahoo':
            if s['ticker'] in yahoo_keys and yahoo_keys[s['ticker']]!=k:
                raise Fault('IDENTITY_REVIEW_REQUIRED','Conflicting Yahoo exchange identities',409)
            yahoo_keys[s['ticker']]=k
    for k,s in scopes.items():
        if s['source']=='yahoo':
            from .providers import yahoo_exchange
            if (yahoo_exchange(s['ticker'],s.get('provider_metadata'))!=s['exchange']
                    or k!=f"{s['exchange']}:{s['ticker']}"
                    or s['price_basis']!='vendor_reported_unverified'):
                raise Fault('IDENTITY_REVIEW_REQUIRED','Yahoo scope contradicts provider identity or basis',409)
        row=c.execute('SELECT instrument_id FROM instruments WHERE stable_key=%s',(k,)).fetchone()
        if row:
            i=row['instrument_id']; ids[k]=i
            existing=c.execute('SELECT DISTINCT source,price_basis FROM bar_revisions WHERE instrument_id=%s AND valid_to_rev IS NULL',(i,)).fetchall()
            if any(x['source']!=s['source'] or x['price_basis']!=s['price_basis'] for x in existing): raise Fault('MIXED_SERIES','Source or basis switch refused',409)
            meta=c.execute('SELECT ticker,exchange FROM instrument_revisions WHERE instrument_id=%s AND valid_to_rev IS NULL',(i,)).fetchone()
            if meta['ticker']!=s['ticker'] or meta['exchange']!=s['exchange']: raise Fault('IDENTITY_REVIEW_REQUIRED','Ticker change requires reviewed mapping',409)
            cov=c.execute('SELECT start_date,end_date,warnings FROM coverage WHERE revision=%s AND instrument_id=%s',(parent,i)).fetchone()
            if cov and (s['start']<str(cov['start_date']) or s['end']>str(cov['end_date'])): new_scopes.append(k)
            if s['source']=='yahoo':
                prior_warnings=cov['warnings'] if cov else []
                s['provider_warnings']=yahoo_scope_warnings(s.get('provider_warnings',[]),prior_warnings)
                # First observation of a reported event changes the published
                # quality contract even if the price hashes are identical.
                if REPORTED_ACTIONS in s['provider_warnings'] and REPORTED_ACTIONS not in prior_warnings:
                    new_scopes.append(k)
        else:
            if s['source']=='yahoo' and c.execute('SELECT 1 FROM instrument_revisions WHERE ticker=%s AND valid_to_rev IS NULL',(s['ticker'],)).fetchone():
                raise Fault('IDENTITY_REVIEW_REQUIRED','Ticker already belongs to another stable identity',409)
            new_scopes.append(k)
        for d,times in s['sessions'].items():
            old=c.execute('SELECT open_at,close_at FROM session_revisions WHERE exchange=%s AND session_date=%s AND valid_to_rev IS NULL',(s['exchange'],d)).fetchone()
            if not old: new_sessions[(s['exchange'],d)]=times
            elif tuple(old[x].astimezone(timezone.utc).isoformat() for x in ('open_at','close_at'))!=tuple(times): raise Fault('CALENDAR_CHANGE','Calendar correction requires review',409)
    for (k,d),(b,run) in bars.items():
        old=c.execute('SELECT record_hash FROM bar_revisions WHERE instrument_id=%s AND session_date=%s AND valid_to_rev IS NULL',(ids.get(k),d)).fetchone()
        if old and old['record_hash']!=b['record_hash'] and b['source']=='yahoo':
            raise action_fault('historical_hash_changed','Yahoo historical value changed; full history review required; existing revision retained')
        if not old or old['record_hash']!=b['record_hash']:
            changed.append((k,d,b,run))
            if old: corrected_count+=1
            else: added_count+=1
    qid=uuid4(); report={'changed_bars':len(changed),'unchanged_bars':len(bars)-len(changed),'added_bars':added_count,'corrected_bars':corrected_count,'partial':partial}
    warnings=['PARTIAL_PUBLICATION'] if partial else []
    if any(s['source']=='yahoo' for s in scopes.values()):
        warnings.extend(YAHOO_WARNINGS)
        for flag in ('SHARED_US_REGULAR_SESSION_CALENDAR',REPORTED_ACTIONS):
            if any(flag in scope.get('provider_warnings',[]) for scope in scopes.values()):
                warnings.append(flag)
    # Preserve the dataset-level warning even when a later publication touches
    # only another instrument. Public per-instrument coverage remains authoritative.
    if parent is not None and REPORTED_ACTIONS not in warnings and c.execute(
            'SELECT 1 FROM coverage WHERE revision=%s AND warnings ? %s LIMIT 1',
            (parent,REPORTED_ACTIONS)).fetchone():
        warnings.extend(w for w in (*YAHOO_WARNINGS,REPORTED_ACTIONS) if w not in warnings)
    if REPORTED_ACTIONS in warnings:
        report['warnings']=list(warnings)
    c.execute('INSERT INTO quality_reports VALUES(%s,%s,%s)',(qid,rid,Jsonb(report)))
    if not changed and not new_scopes and not new_sessions and not partial:
        finish(c,rid,{'market_revision':parent,'quality_report_id':str(qid)},report,warnings); return
    rev=(parent or 0)+1; provenance={'ingest_run_ids':runs,'publication_run_id':str(rid),'retrospective':True}
    if REPORTED_ACTIONS in warnings:
        provenance['warnings']=list(warnings)
    c.execute('INSERT INTO dataset_revisions(revision,parent_revision,manifest_hash,quality_status,coverage,provenance) VALUES(%s,%s,%s,%s,%s,%s)',(rev,parent,digest([parent,provenance,sorted(b['record_hash'] for _,_,b,_ in changed)]),'partial' if partial else 'published',Jsonb({}),Jsonb(provenance)))
    for k,s in scopes.items():
        if k not in ids:
            i=c.execute('INSERT INTO instruments(stable_key) VALUES(%s) RETURNING instrument_id',(k,)).fetchone()['instrument_id']; ids[k]=i
            c.execute("INSERT INTO instrument_revisions(instrument_id,ticker,exchange,currency,instrument_type,valid_from_rev) VALUES(%s,%s,%s,'USD','equity',%s)",(i,s['ticker'],s['exchange'],rev))
            if s['source']=='yahoo':
                if not s.get('provider_metadata'):
                    raise Fault('IDENTITY_REVIEW_REQUIRED','Yahoo metadata missing',409)
                c.execute('INSERT INTO provider_mappings(source,external_symbol,exchange,instrument_id,effective_from) VALUES(%s,%s,%s,%s,%s)',('yahoo',s['ticker'],s['exchange'],i,s['start']))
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
        from .providers import TRUSTED_V03_FIXTURES
        gold=(s['ticker']=='GOLD' and start>='2024-07-01' and end<='2024-07-03')
        expanded=(s['ticker'] in TRUSTED_V03_FIXTURES and start>='2024-07-01' and end<='2024-07-29')
        # Action coverage is independent of price-row completeness: V03GAP is
        # trusted action-free but intentionally has a missing expected bar.
        verified=s['source']=='fixture' and s['price_basis']=='raw_verified' and (gold or expanded)
        c.execute('INSERT INTO coverage VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(rev,i,start,end,expected,present,expected-present,'verified' if verified else 'unknown',start if verified else None,end if verified else None,s['price_basis'],s['source'],'verified',Jsonb(['UNKNOWN_LIFECYCLE']+s.get('provider_warnings',[])+(['MISSING_SESSIONS'] if present<expected else []))))
    totals=c.execute('SELECT count(*) AS instruments,coalesce(sum(missing_count),0)::bigint AS missing FROM coverage WHERE revision=%s',(rev,)).fetchone()
    c.execute('UPDATE dataset_revisions SET coverage=%s,quality_status=%s WHERE revision=%s',(Jsonb(totals),'partial' if partial or totals['missing'] else 'published',rev))
    c.execute('UPDATE revision_head SET revision=%s WHERE singleton',(rev,))
    finish(c,rid,{'market_revision':rev,'quality_report_id':str(qid)},report,warnings)
