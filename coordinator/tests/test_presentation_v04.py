"""Test the optional presentation consumer with synthetic published metadata."""
import copy
import csv
import json
import re
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from coordinator.engine import Engine, Failed
from coordinator.presentation import Presentation, TABLES, export_path, write_page
from test_policy_v04 import relaxed, V04
from test_refresh_v03 import Store


class Cursor:
    def __init__(self, rows=()): self.rows=list(rows)
    def fetchall(self): return copy.deepcopy(self.rows)


class Reader:
    """Only allow parameterized SELECTs over published views inside READ ONLY."""
    def __init__(self, manifest):
        self.manifest=manifest; self.calls=[]; self.readonly=False; self.in_tx=False
        self.mismatch=None
        p='explorer/0/'
        steps=manifest['steps']
        self.ids={owner:steps[p+step]['result_ids'][key] for owner,step,key in (
            ('signal','signals','signal_run_id'),('screen','screen','screening_run_id'),
            ('backtest','backtest','backtest_run_id'),('A','A','evaluation_run_id'),
            ('B','B','evaluation_run_id'),('C','C','evaluation_run_id'))}
        rev=manifest['resolved']['market_revision']; c=manifest['config']
        self.manifests={
            'market_read.published_datasets_v1':{'revision':rev,'manifest_hash':'test'},
            'signal_read.signal_runs_v1':{'signal_run_id':self.ids['signal'],'market_revision':rev,
                 'strategy_version_id':c['strategy_version_id'],'universe':manifest['resolved']['instrument_ids'],
                 'start_date':date.fromisoformat(c['start_date']),'end_date':date.fromisoformat(c['end_date'])},
            'signal_read.screening_runs_v1':{'screening_run_id':self.ids['screen'],'signal_run_id':self.ids['signal'],'as_of':date.fromisoformat(c['as_of'])},
            'backtest_read.runs_v1':{'backtest_run_id':self.ids['backtest'],'signal_run_id':self.ids['signal'],'market_revision':rev,'start_date':date.fromisoformat(c['start_date']),'end_date':date.fromisoformat(c['end_date'])},
        }
        self.evals={self.ids[p]:{'evaluation_run_id':self.ids[p],'pack':p,'input_run_id':self.ids[source],'market_revision':rev,'metric_set_version':'metrics-1'}
                    for p,source in [('A','screen'),('B','backtest'),('C','signal')]}

    @contextmanager
    def transaction(self):
        assert not self.in_tx
        self.in_tx=True
        try: yield
        finally: self.readonly=False; self.in_tx=False

    def execute(self, sql, args=()):
        self.calls.append((sql,args)); assert self.in_tx
        if sql.startswith('SET TRANSACTION'):
            assert sql=='SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'
            self.readonly=True; return Cursor()
        assert self.readonly and sql.startswith('SELECT ') and 'SELECT *' not in sql and '_private' not in sql
        table=re.search(r' FROM (\w+\.\w+)',sql).group(1)
        assert table in {t.view for t in TABLES.values()}
        assert 'WHERE ' in sql and '%s' in sql
        if sql.endswith('LIMIT 2'):
            row=copy.deepcopy(self.evals[args[0]] if table=='evaluation_read.runs_v1' else self.manifests[table])
            if table==self.mismatch: row['market_revision']=-1
            return Cursor([row])
        assert ' ORDER BY ' in sql and sql.endswith('LIMIT %s OFFSET %s')
        cols=sql.split(' FROM ',1)[0].removeprefix('SELECT ').split(',')
        return Cursor([{c: (args[0] if c in ('revision','signal_run_id','screening_run_id','backtest_run_id','evaluation_run_id') else None) for c in cols} for _ in range(args[-2])])


@pytest.fixture
def scope():
    s,f=Store(relaxed()),V04(); manifest=Engine(s,f).run(s.id)
    return manifest, Reader(manifest)


@pytest.mark.parametrize('name',sorted(TABLES))
def test_every_table_is_scoped_and_bounded(scope,name):
    m,db=scope; page=Presentation(db).page(m,0,name,limit=2,offset=3)
    t=TABLES[name]; query,args=db.calls[-1]
    assert f'FROM {t.view} WHERE {t.key}=%s' in query
    assert args[0]==(m['resolved']['market_revision'] if t.owner=='market' else db.ids[t.owner])
    assert args[-2:]==(3,3)
    assert len(page['rows'])==2 and page['has_more'] is True and page['next_offset']==5
    assert page['columns']==t.columns.split(',')
    if t.instrument: assert 'instrument_id=ANY(%s)' in query and args[1]==[101,102]
    if t.dated: assert 'session_date BETWEEN %s AND %s' in query and args[-4:-2]==('2024-07-01','2024-07-03')


@pytest.mark.parametrize('table,limit,offset,branch',[('private',1,0,0),('signals',0,0,0),('signals',1001,0,0),('signals',1,-1,0),('signals',1,1000001,0),('signals',1,0,1),('signals; DROP',1,0,0)])
def test_invalid_export_request_does_not_query(scope,table,limit,offset,branch):
    m,db=scope
    with pytest.raises(ValueError): Presentation(db).page(m,branch,table,limit,offset)
    assert not db.calls


def test_blocked_or_failed_artifact_cannot_be_exported(scope):
    m,db=scope; m['steps']['explorer/0/B']['state']='blocked'
    with pytest.raises(Failed,match='EXPORT_ARTIFACT_NOT_SUCCEEDED'): Presentation(db).page(m,0,'pack-B-metrics')
    assert not db.calls


@pytest.mark.parametrize('view,table',[('signal_read.signal_runs_v1','signals'),('backtest_read.runs_v1','trades'),('evaluation_read.runs_v1','forward-events')])
def test_lineage_mismatch_stops_before_detail_query(scope,view,table):
    m,db=scope; db.mismatch=view
    with pytest.raises(Failed,match='EXPORT_LINEAGE_MISMATCH'): Presentation(db).page(m,0,table)
    assert not any('ORDER BY' in sql for sql,_ in db.calls)


def test_existing_signal_reuse_and_dates(scope):
    m,db=scope; m['config']['signal_run_id']=db.ids['signal']; m['config'].pop('strategy_version_id')
    m['resolved']['strategy_version_id']=db.manifests['signal_read.signal_runs_v1']['strategy_version_id']
    m['steps'].pop('explorer/0/signals')
    m['config']['start_date']='2024-07-02'; db.manifests['signal_read.signal_runs_v1']['start_date']=date(2024,7,1)
    page=Presentation(db).page(m,0,'signals',limit=1)
    assert page['artifact_id']==db.ids['signal'] and db.calls[-1][1][-4:-2]==('2024-07-02','2024-07-03')


def test_no_pinned_revision_or_universe(scope):
    m,db=scope; m['resolved'].pop('instrument_ids')
    with pytest.raises(Failed,match='NO_PINNED_UNIVERSE'): Presentation(db).page(m,0,'coverage')
    assert not db.calls


@pytest.mark.parametrize('name',['../x.csv','a/b.csv','a\\b.csv','/tmp/x.csv','x.txt','.x.csv','CON.csv','LPT1.csv'])
def test_unsafe_filename_refused(tmp_path,name):
    with pytest.raises(ValueError): export_path(str(tmp_path),name)


def test_repo_export_refused(tmp_path):
    (tmp_path/'.git').mkdir(); sub=tmp_path/'data'; sub.mkdir()
    with pytest.raises(ValueError): export_path(str(sub),'x.csv')


def test_csv_local_exclusive_and_formula_safe(tmp_path):
    path=export_path(str(tmp_path),'synthetic-page.csv')
    page={'table':'test','columns':['warning','metric','reason','provenance'],'rows':[{'warning':'=1+1','metric':Decimal('-0.5'),'reason':None,'provenance':{'source':'fixture'}}], 'has_more':False}
    result=write_page(page,path)
    assert result['row_count']==1 and 'rows' not in result and str(tmp_path) not in json.dumps(result)
    with path.open(newline='') as f:
        rows=list(csv.reader(f))
    assert rows[1]==["'=1+1",'-0.5','','{"source": "fixture"}']
    with pytest.raises(FileExistsError): write_page(page,path)
    assert len(rows)==2


def test_export_disabled_without_dedicated_credentials(monkeypatch,capsys):
    import sys
    from coordinator.__main__ import main
    monkeypatch.delenv('RESEARCH_PRESENTATION_DSN',raising=False)
    monkeypatch.setattr(sys,'argv',['coordinator','export','--experiment',str(uuid4()),'--table','signals','--filename','x.csv'])
    assert main()==3 and 'PRESENTATION_NOT_CONFIGURED' in capsys.readouterr().out


@pytest.mark.parametrize('role,superuser,allowed',[('research_presentation',False,True),('coordinator_runtime',False,False),('postgres',True,False),('research_presentation',True,False)])
def test_presentation_connection_requires_dedicated_nonprivileged_role(monkeypatch,role,superuser,allowed):
    import sys
    from types import ModuleType
    class Connection:
        closed=False
        def execute(self,sql):
            assert 'current_user' in sql and 'pg_roles' in sql
            class Row:
                def fetchone(self): return {'role':role,'rolsuper':superuser,'rolcreaterole':False,'rolcreatedb':False,'rolbypassrls':False}
            return Row()
        def close(self): self.closed=True
    db=Connection()
    def connect(dsn,**kwargs):
        assert dsn=='synthetic-dsn' and kwargs['autocommit'] is True
        assert 'default_transaction_read_only=on' in kwargs['options']
        return db
    pg=ModuleType('psycopg'); pg.connect=connect
    rows=ModuleType('psycopg.rows'); rows.dict_row=object()
    monkeypatch.setitem(sys.modules,'psycopg',pg); monkeypatch.setitem(sys.modules,'psycopg.rows',rows)
    if allowed:
        p=Presentation.connect('synthetic-dsn'); assert p.db is db; p.close()
    else:
        with pytest.raises(Failed,match='PRESENTATION_ROLE_REQUIRED'): Presentation.connect('synthetic-dsn')
    assert db.closed
