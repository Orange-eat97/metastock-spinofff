"""Optional read-only result consumer. No runtime grants or financial calculations.

The integration lead must provision the dedicated research_presentation role and
approved external export directory. No fallback to the Coordinator runtime DSN.
"""
import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from .engine import Failed

MAX_PAGE = 1000
MAX_OFFSET = 1_000_000
ROLE = 'research_presentation'


@dataclass(frozen=True)
class Table:
    view: str
    columns: str
    order: str
    owner: str
    key: str
    dated: bool = False
    instrument: bool = False


# Fixed SQL identifiers and ordering from published v1 contracts. Only bound
# values originate from the manifest or CLI. No arbitrary query interface.
TABLES = {
    'dataset': Table('market_read.published_datasets_v1', 'revision,parent_revision,published_at,manifest_hash,quality_status,coverage,provenance', 'revision', 'market','revision'),
    'coverage': Table('market_read.coverage_v1', 'revision,instrument_id,start_date,end_date,expected_count,present_count,missing_count,action_coverage,action_coverage_start,action_coverage_end,price_basis,source,calendar_status,warnings', 'instrument_id', 'market','revision', instrument=True),
    'signal-run': Table('signal_read.signal_runs_v1', 'signal_run_id,strategy_version_id,market_revision,universe,start_date,end_date,input_basis,semantics_version,implementation_version,config_hash,warnings,diagnostics,backend,build,dependency_digest,coverage', 'signal_run_id','signal','signal_run_id'),
    'signals': Table('signal_read.signals_v1', 'signal_run_id,instrument_id,session_date,entry_signal,exit_signal,data_status,reason,outputs', 'instrument_id,session_date','signal','signal_run_id', dated=True,instrument=True),
    'conditions': Table('signal_read.condition_results_v1', 'signal_run_id,instrument_id,session_date,node_id,value_bool,value_num,status,reason', 'instrument_id,session_date,node_id','signal','signal_run_id', dated=True,instrument=True),
    'screening-run': Table('signal_read.screening_runs_v1','screening_run_id,signal_run_id,as_of,counts,warnings,config_hash,implementation_version,build,dependency_digest','screening_run_id','screen','screening_run_id'),
    'screening': Table('signal_read.screening_results_v1','screening_run_id,instrument_id,as_of,status,outputs,reason,sort_rank','instrument_id','screen','screening_run_id',instrument=True),
    'backtest-run': Table('backtest_read.runs_v1','backtest_run_id,signal_run_id,market_revision,start_date,end_date,execution_config,config_hash,implementation_version,execution_semantics,currency,warnings,summary,input_manifest,backend_version,build,dependency_digest','backtest_run_id','backtest','backtest_run_id'),
    'instruments': Table('backtest_read.instrument_results_v1','backtest_run_id,instrument_id,status,reason,initial_cash,final_equity,open_quantity,realised_pnl,unrealised_pnl,trade_count,warnings,price_basis','instrument_id','backtest','backtest_run_id',instrument=True),
    'trades': Table('backtest_read.trades_v1','backtest_run_id,instrument_id,trade_id,entry_fill_id,exit_fill_id,entry_session,exit_session,net_pnl,holding_sessions,exit_reason','instrument_id,entry_session,trade_id','backtest','backtest_run_id',instrument=True),
    'equity': Table('backtest_read.equity_v1','backtest_run_id,instrument_id,session_date,cash,quantity,mark_price,market_value,equity','instrument_id,session_date','backtest','backtest_run_id',instrument=True),
}
for pack in ('A','B','C'):
    TABLES['pack-'+pack+'-run'] = Table('evaluation_read.runs_v1','evaluation_run_id,pack,input_run_id,market_revision,metric_set_version,config,config_hash,implementation_version,warnings,summary,build_id,dependency_lock_digest,created_at','evaluation_run_id',pack,'evaluation_run_id')
    TABLES['pack-'+pack+'-metrics'] = Table('evaluation_read.metrics_v1','evaluation_run_id,scope_key,metric_name,horizon_sessions,instrument_id,value,unit,sample_count,status,reason,provenance','scope_key,metric_name,horizon_sessions',pack,'evaluation_run_id')
TABLES['forward-events'] = Table('evaluation_read.forward_events_v1','evaluation_run_id,instrument_id,signal_session,horizon_sessions,entry_session,endpoint_session,entry_price,endpoint_price,return_fraction,mfe_fraction,mae_fraction,status,reason','instrument_id,signal_session,horizon_sessions','C','evaluation_run_id',instrument=True)


def uid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise Failed('INVALID_EXPORT_LINEAGE') from None


class Scope:
    """Resolve only persisted, succeeded artifacts of one experiment branch."""
    def __init__(self, manifest, branch):
        if type(branch) is not int or not 0 <= branch < 50:
            raise ValueError('branch must be 0–49')
        self.manifest = manifest
        self.config = manifest['config']
        self.resolved = manifest['resolved']
        self.steps = manifest['steps']
        self.prefix = f'explorer/{branch}/'
        self.branch = branch
        versions = self.config.get('strategy_version_ids', [])
        if branch >= (len(versions) or 1):
            raise ValueError('branch is not in the experiment')
        self.revision = self.resolved.get('market_revision')
        if type(self.revision) is not int or self.revision <= 0:
            raise Failed('NO_PINNED_REVISION')
        self.ids = self.resolved.get('instrument_ids', [])
        if (not isinstance(self.ids, list) or not 1 <= len(self.ids) <= 1000 or
            any(type(i) is not int or i <= 0 for i in self.ids) or len(set(self.ids)) != len(self.ids)):
            raise Failed('NO_PINNED_UNIVERSE')
        self.start = self.config.get('start_date',self.config.get('as_of'))
        self.end = self.config.get('end_date',self.config.get('as_of'))

    def result(self, suffix, key):
        step = self.steps.get(self.prefix+suffix, {})
        if step.get('state') != 'succeeded':
            raise Failed('EXPORT_ARTIFACT_NOT_SUCCEEDED')
        return uid(step.get('result_ids', {}).get(key))

    def signal_id(self):
        if self.config.get('signal_run_id'):
            return uid(self.config['signal_run_id'])
        return self.result('signals','signal_run_id')

    def strategy_id(self):
        if self.config.get('strategy_version_ids'):
            return uid(self.config['strategy_version_ids'][self.branch])
        if self.config.get('strategy_version_id'):
            return uid(self.config['strategy_version_id'])
        if self.config.get('signal_run_id'):
            return uid(self.resolved.get('strategy_version_id'))
        register = self.steps.get('register', {})
        if register.get('state') != 'succeeded':
            raise Failed('EXPORT_ARTIFACT_NOT_SUCCEEDED')
        return uid(register.get('result_ids',{}).get('strategy_version_id'))

    def owner_id(self, owner):
        if owner == 'market': return self.revision
        if owner == 'signal': return self.signal_id()
        if owner == 'screen': return self.result('screen','screening_run_id')
        if owner == 'backtest': return self.result('backtest','backtest_run_id')
        return self.result(owner,'evaluation_run_id')


class Presentation:
    def __init__(self, db):
        self.db = db

    @classmethod
    def connect(cls, dsn):
        # Local import preserves the core CLI's optional reporting surface.
        import psycopg
        from psycopg.rows import dict_row
        db = psycopg.connect(dsn, autocommit=True, row_factory=dict_row, connect_timeout=5,
                             options='-c default_transaction_read_only=on -c statement_timeout=5000')
        try:
            role = db.execute('SELECT current_user AS role, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()
            if not role or role['role'] != ROLE or any(role[k] for k in ('rolsuper','rolcreaterole','rolcreatedb','rolbypassrls')):
                raise Failed('PRESENTATION_ROLE_REQUIRED')
        except BaseException:
            db.close()
            raise
        return cls(db)

    def close(self):
        self.db.close()

    def one(self, table_name, value):
        t = TABLES[table_name]
        rows = self.db.execute(f'SELECT {t.columns} FROM {t.view} WHERE {t.key}=%s LIMIT 2',(value,)).fetchall()
        if len(rows) != 1:
            raise Failed('PUBLISHED_MANIFEST_UNAVAILABLE')
        return rows[0]

    def verify(self, scope, owner):
        # Check producer lineage before reading detailed records. No private joins.
        ds = self.one('dataset',scope.revision)
        saved_hash = scope.resolved.get('dataset', {}).get('manifest_hash')
        if ds['revision'] != scope.revision or (saved_hash and ds['manifest_hash'] != saved_hash):
            raise Failed('EXPORT_LINEAGE_MISMATCH')
        if owner == 'market': return
        sig = self.one('signal-run',scope.signal_id())
        if (uid(sig['signal_run_id']) != scope.signal_id() or sig['market_revision'] != scope.revision
                or uid(sig['strategy_version_id']) != scope.strategy_id()
                or sorted(sig['universe']) != sorted(scope.ids)
                or not scope.start or not scope.end
                or not str(sig['start_date']) <= scope.start <= scope.end <= str(sig['end_date'])):
            raise Failed('EXPORT_LINEAGE_MISMATCH')
        if owner == 'signal': return
        if owner in ('screen','A'):
            sc = self.one('screening-run',scope.owner_id('screen'))
            if (uid(sc['screening_run_id']) != scope.owner_id('screen') or uid(sc['signal_run_id']) != scope.signal_id()
                    or str(sc['as_of']) != scope.config.get('as_of')):
                raise Failed('EXPORT_LINEAGE_MISMATCH')
            if owner == 'screen': return
        if owner in ('backtest','B'):
            bt = self.one('backtest-run',scope.owner_id('backtest'))
            if (uid(bt['backtest_run_id']) != scope.owner_id('backtest') or uid(bt['signal_run_id']) != scope.signal_id()
                    or bt['market_revision'] != scope.revision or str(bt['start_date']) != scope.start or str(bt['end_date']) != scope.end):
                raise Failed('EXPORT_LINEAGE_MISMATCH')
            if owner == 'backtest': return
        if owner in ('A','B','C'):
            ev = self.one('pack-'+owner+'-run',scope.owner_id(owner))
            input_owner = {'A':'screen','B':'backtest','C':'signal'}[owner]
            if (uid(ev['evaluation_run_id']) != scope.owner_id(owner) or ev['pack'] != owner
                    or uid(ev['input_run_id']) != scope.owner_id(input_owner) or ev['market_revision'] != scope.revision
                    or ev['metric_set_version'] != scope.config.get('metric_set_version','metrics-1')):
                raise Failed('EXPORT_LINEAGE_MISMATCH')

    def page(self, manifest, branch, table_name, limit=MAX_PAGE, offset=0):
        if table_name not in TABLES or type(limit) is not int or not 1 <= limit <= MAX_PAGE or type(offset) is not int or not 0 <= offset <= MAX_OFFSET:
            raise ValueError('invalid export table or pagination')
        t = TABLES[table_name]
        scope = Scope(manifest,branch)
        key = scope.owner_id(t.owner)  # Fail before any SQL on an unavailable artifact.
        clauses = [f'{t.key}=%s']
        args = [key]
        if t.instrument:
            clauses.append('instrument_id=ANY(%s)'); args.append(scope.ids)
        if t.dated:
            clauses.append('session_date BETWEEN %s AND %s'); args.extend([scope.start,scope.end])
        # Bound every page including manifest/metadata reads. No array over HTTP.
        sql = f'SELECT {t.columns} FROM {t.view} WHERE '+ ' AND '.join(clauses)+f' ORDER BY {t.order} LIMIT %s OFFSET %s'
        args.extend([limit+1,offset])
        with self.db.transaction():
            self.db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            self.verify(scope,t.owner)
            rows = self.db.execute(sql,tuple(args)).fetchall()
        return {'table':table_name,'branch':branch,'market_revision':scope.revision,'artifact_id':key,
                'columns':t.columns.split(','),'rows':rows[:limit],'has_more':len(rows)>limit,
                'next_offset':offset+limit if len(rows)>limit and offset+limit<=MAX_OFFSET else None}


def csv_cell(value):
    if value is None: return ''
    if isinstance(value,(dict,list)):
        value=json.dumps(value,ensure_ascii=False,default=str,allow_nan=False)
    # Prevent formula execution when opening textual cells in spreadsheet tools.
    if isinstance(value,str) and (value.lstrip().startswith(('=','+','-','@')) or value.startswith(('\t','\r','\n'))):
        return "'"+value
    return value


def export_path(directory, filename):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,115}\.csv',filename):
        raise ValueError('filename must be a safe CSV basename')
    if filename.split('.', 1)[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:
        raise ValueError('reserved filename')
    root=Path(directory)
    if not root.is_absolute(): raise ValueError('export directory must be absolute')
    root=root.resolve(strict=True)
    if not root.is_dir() or any((p/'.git').exists() for p in (root,*root.parents)):
        raise ValueError('export directory must exist outside a Git worktree')
    return root/filename


def write_page(page, path):
    # Exclusive creation prevents overwriting or following an existing symlink.
    # Report only page metadata; the data stays in the local file.
    with path.open('x',encoding='utf-8',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(page['columns'])
        for row in page['rows']:
            writer.writerow([csv_cell(row[col]) for col in page['columns']])
    return {**{k:v for k,v in page.items() if k not in ('rows','columns')},'row_count':len(page['rows']),'filename':path.name}
