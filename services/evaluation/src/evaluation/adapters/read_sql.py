"""Explicit-column reads of published upstream contracts, no private upstream access."""
from collections import defaultdict
from datetime import date
from uuid import UUID
from .postgres import connect
from ..domain.errors import ServiceError
from ..domain.comparison import validate_comparison
from ..domain.research import PRICE_SERIES, research_mode, backtest_mode


def groups(rows):
    out=defaultdict(list)
    for row in rows: out[row['instrument_id']].append(row)
    return out


def batches(values, size=32):
    for j in range(0,len(values),size): yield values[j:j+size]


def one(conn, sql, params):
    row=conn.execute(sql,params).fetchone()
    if row is None: raise ServiceError('MISSING_INPUT','Published input ID not found',404)
    return row


def universe(value):
    # The shared contract uses a JSON array of canonical bigint IDs.
    if not isinstance(value,list) or any(type(i) is not int or i<=0 for i in value) or len(set(value))!=len(value):
        raise ServiceError('INVALID_ARTIFACT','Invalid upstream universe',409)
    if len(value)>1000: raise ServiceError('LIMIT_EXCEEDED','Maximum 1000 instruments')
    return sorted(value)


SIGNAL="SELECT signal_run_id,strategy_version_id,market_revision,universe,start_date,end_date,initialisation,input_basis,implementation_version,semantics_version,config_hash,warnings FROM signal_read.signal_runs_v1 WHERE signal_run_id=%s"
BACKTEST="SELECT backtest_run_id,signal_run_id,market_revision,start_date,end_date,execution_config,config_hash,implementation_version,execution_semantics,currency,warnings FROM backtest_read.runs_v1 WHERE backtest_run_id=%s"
SCREEN="SELECT screening_run_id,signal_run_id,as_of,counts,warnings FROM signal_read.screening_runs_v1 WHERE screening_run_id=%s"
INTERVAL="valid_from_rev<=%s AND (valid_to_rev IS NULL OR %s<valid_to_rev)"


class SqlReader:
    def __init__(self, repository, connection=connect):
        self.repository,self.connection=repository,connection

    def admit(self, operation, payload):
        if operation=='comparisons':
            runs=self.repository.evaluation_runs(payload['evaluation_run_ids'])
            validate_comparison(runs,payload['policy'].get('changed_dimension'))
            return {'request':payload}
        with self.connection() as c:
            screen=bt=None
            if operation=='screening-evaluations':
                screen=one(c,SCREEN,(payload['screening_run_id'],)); sid=screen['signal_run_id']; pack='A'
            elif operation=='backtest-evaluations':
                bt=one(c,BACKTEST,(payload['backtest_run_id'],)); sid=bt['signal_run_id']; pack='B'
            else:
                sid=payload['signal_run_id']; pack='C'
            sig=one(c,SIGNAL,(sid,)); rev=sig['market_revision']; ids=universe(sig['universe'])
            ds=one(c,'SELECT revision,published_at,manifest_hash,quality_status FROM market_read.published_datasets_v1 WHERE revision=%s',(rev,))
            if bt and (bt['market_revision']!=rev or bt['currency']!='USD'):
                raise ServiceError('INCOMPATIBLE_REVISION','Backtest revision or currency does not match',409)
            mode=backtest_mode(bt['execution_config'],bt['execution_semantics']) if bt else research_mode(payload) if pack=='C' else None
            if screen: start=end=screen['as_of']
            elif bt: start,end=bt['start_date'],bt['end_date']
            else: start,end=date.fromisoformat(payload['start_date']),date.fromisoformat(payload['end_date'])
            if not sig['start_date']<=start<=end<=sig['end_date'] or (end-start).days>3660:
                raise ServiceError('INVALID_DATE_RANGE','Dates must be inside the pinned signal range and at most ten years')
            basis_rows=c.execute('SELECT instrument_id,price_basis FROM market_read.coverage_v1 WHERE revision=%s AND instrument_id=ANY(%s) ORDER BY instrument_id',(rev,ids)).fetchall()
            basis={str(r['instrument_id']):r['price_basis'] for r in basis_rows}
            comp=dict(market_revision=rev,universe=ids,date_range=[start.isoformat(),end.isoformat()],horizons=payload.get('horizons'),price_basis={'signal_manifest':sig['input_basis'],'market_coverage':basis},execution_config=bt['execution_config'] if bt else None,execution_semantics=bt['execution_semantics'] if bt else None,signal_semantics=sig['semantics_version'],currency='USD')
            config=dict(request=payload,pack=pack,signal=sig,screening=screen,backtest=bt,dataset=ds,compatibility=comp)
            if mode==PRICE_SERIES:
                # New opt-in config records immutable per-symbol source/coverage. Legacy
                # strict admission keeps the old shape and canonical request/hash.
                inputs=c.execute('SELECT instrument_id,price_basis,source,action_coverage,action_coverage_start,action_coverage_end,calendar_status,warnings FROM market_read.coverage_v1 WHERE revision=%s AND instrument_id=ANY(%s) ORDER BY instrument_id',(rev,ids)).fetchall()
                config.update(research_mode=mode,market_inputs={str(r['instrument_id']):r for r in inputs})
            return config

    def screening_rows(self, config):
        screen=config['screening']; ids=config['compatibility']['universe']
        with self.connection() as c:
            rows=c.execute('SELECT instrument_id,status,as_of FROM signal_read.screening_results_v1 WHERE screening_run_id=%s ORDER BY instrument_id',(screen['screening_run_id'],)).fetchall()
            if any(r['as_of'].isoformat()!=config['compatibility']['date_range'][0] for r in rows):
                raise ServiceError('INVALID_ARTIFACT','Screening as-of mismatch',409)
            conditions=[]
            if c.execute("SELECT to_regclass('signal_read.condition_results_v1') AS name").fetchone()['name']:
                # S2 publishes Boolean diagnostics; exclude nodes with known numeric outputs.
                conditions=c.execute('''SELECT instrument_id,node_id,value_bool FROM signal_read.condition_results_v1
                    WHERE signal_run_id=%s AND session_date=%s AND instrument_id=ANY(%s)
                    AND node_id NOT IN (SELECT node_id FROM signal_read.condition_results_v1 WHERE signal_run_id=%s AND value_num IS NOT NULL)
                    ORDER BY node_id,instrument_id''',(screen['signal_run_id'],screen['as_of'],ids,screen['signal_run_id'])).fetchall()
            return rows,conditions

    def backtest_batches(self, config):
        rid=config['backtest']['backtest_run_id']; ids=config['compatibility']['universe']
        start,end=config['compatibility']['date_range']
        with self.connection() as c:
            all_results=c.execute('SELECT instrument_id,status,reason,initial_cash,final_equity,open_quantity,realised_pnl,unrealised_pnl,trade_count FROM backtest_read.instrument_results_v1 WHERE backtest_run_id=%s ORDER BY instrument_id',(rid,)).fetchall()
            if [r['instrument_id'] for r in all_results]!=ids:
                raise ServiceError('INVALID_ARTIFACT','Backtest universe mismatch',409)
            native=bool(c.execute("SELECT to_regclass('backtest_read.backend_metrics_v1') AS name").fetchone()['name'])
            for batch in batches(all_results):
                b=[r['instrument_id'] for r in batch]
                equities=groups(c.execute('SELECT instrument_id,session_date,equity,quantity FROM backtest_read.equity_v1 WHERE backtest_run_id=%s AND instrument_id=ANY(%s) AND session_date BETWEEN %s AND %s ORDER BY instrument_id,session_date',(rid,b,start,end)).fetchall())
                trades=groups(c.execute('SELECT instrument_id,trade_id,net_pnl,holding_sessions FROM backtest_read.trades_v1 WHERE backtest_run_id=%s AND instrument_id=ANY(%s) ORDER BY instrument_id,trade_id',(rid,b)).fetchall())
                native_rows=groups(c.execute('SELECT instrument_id,metric_name,value,unit,backend_version,status,reason FROM backtest_read.backend_metrics_v1 WHERE backtest_run_id=%s AND instrument_id=ANY(%s) ORDER BY instrument_id,metric_name',(rid,b)).fetchall()) if native else {}
                for r in batch:
                    i=r['instrument_id']; yield r,equities.get(i,[]),trades.get(i,[]),native_rows.get(i,[])

    def forward_batches(self,config):
        sig=config['signal']; rid=sig['signal_run_id']; rev=sig['market_revision']; ids=config['compatibility']['universe']; start,end=map(date.fromisoformat,config['compatibility']['date_range']); horizon=max(config['request']['horizons'])
        with self.connection() as c:
            instruments=c.execute(f'SELECT instrument_id,exchange,currency,listed_on,delisted_on FROM market_read.instruments_v1 WHERE instrument_id=ANY(%s) AND {INTERVAL} ORDER BY instrument_id',(ids,rev,rev)).fetchall()
            if [r['instrument_id'] for r in instruments]!=ids or any(r['currency']!='USD' for r in instruments): raise ServiceError('INVALID_ARTIFACT','Market universe or currency mismatch',409)
            grids={}; boundaries={}
            for exchange in sorted({r['exchange'] for r in instruments}):
                params=(exchange,rev,rev,start,end)
                before=c.execute(f'SELECT session_date FROM market_read.sessions_v1 WHERE exchange=%s AND {INTERVAL} AND session_date BETWEEN %s AND %s ORDER BY session_date',params).fetchall()
                after=c.execute(f'SELECT session_date FROM market_read.sessions_v1 WHERE exchange=%s AND {INTERVAL} AND session_date>%s ORDER BY session_date LIMIT %s',(exchange,rev,rev,end,horizon)).fetchall()
                grids[exchange]=[r['session_date'] for r in before+after]
                # Maximum published coverage end for the exchange, not each symbol's last observed bar.
                boundaries[exchange]=c.execute('''SELECT max(c.end_date) AS boundary FROM market_read.coverage_v1 c
                    JOIN market_read.instruments_v1 i ON i.instrument_id=c.instrument_id
                    WHERE c.revision=%s AND i.exchange=%s AND i.valid_from_rev<=%s AND (i.valid_to_rev IS NULL OR %s<i.valid_to_rev)''',(rev,exchange,rev,rev)).fetchone()['boundary']
            last=max([end]+[d for grid in grids.values() for d in grid])
            for batch in batches(instruments):
                b=[r['instrument_id'] for r in batch]
                coverage={r['instrument_id']:r for r in c.execute('SELECT instrument_id,action_coverage,action_coverage_start,action_coverage_end,price_basis,source,calendar_status,warnings FROM market_read.coverage_v1 WHERE revision=%s AND instrument_id=ANY(%s)',(rev,b)).fetchall()}
                signals=groups(c.execute('SELECT instrument_id,session_date,entry_signal FROM signal_read.signals_v1 WHERE signal_run_id=%s AND instrument_id=ANY(%s) AND session_date BETWEEN %s AND %s ORDER BY instrument_id,session_date',(rid,b,start,end)).fetchall())
                bars=groups(c.execute(f'SELECT instrument_id,session_date,open,high,low,close,volume,price_basis,source FROM market_read.daily_ohlcv_v1 WHERE instrument_id=ANY(%s) AND {INTERVAL} AND session_date BETWEEN %s AND %s ORDER BY instrument_id,session_date',(b,rev,rev,start,last)).fetchall())
                actions=groups(c.execute(f'SELECT instrument_id,ex_date FROM market_read.corporate_actions_v1 WHERE instrument_id=ANY(%s) AND {INTERVAL} AND ex_date BETWEEN %s AND %s ORDER BY instrument_id,ex_date',(b,rev,rev,start,last)).fetchall())
                for r in batch:
                    i=r['instrument_id']; grid=[d for d in grids[r['exchange']] if r['listed_on'] is None or d>=r['listed_on']]
                    s={x['session_date']:x['entry_signal'] for x in signals[i]}; p={x['session_date']:x for x in bars[i]}
                    if len(s)!=len(signals[i]) or len(p)!=len(bars[i]) or not set(s)<=set(grid): raise ServiceError('INVALID_ARTIFACT','Duplicate or unaligned pinned input',409)
                    yield i,grid,s,p,coverage.get(i,{}),[x['ex_date'] for x in actions[i]],boundaries[r['exchange']],r['delisted_on']
