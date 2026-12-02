import csv
from datetime import date,timedelta,datetime,timezone
from dataclasses import dataclass
import time
import pandas as pd
from .domain import Fault, safe_file, sessions
from .action_policy import ACTION_POLICIES, REPORTED_ACTIONS, YAHOO_WARNINGS, reported_action

FIXTURE = [dict(ticker='GOLD',date=d,open=o,high=h,low=l,close=c,volume=100) for d,o,h,l,c in [('2024-07-01',10,11,9,10),('2024-07-02',11,12,10,12),('2024-07-03',13,13,13,13)]]
V03_DATES = ('2024-07-01','2024-07-02','2024-07-03','2024-07-05','2024-07-08',
             '2024-07-09','2024-07-10','2024-07-11','2024-07-12','2024-07-15',
             '2024-07-16','2024-07-17','2024-07-18','2024-07-19','2024-07-22',
             '2024-07-23','2024-07-24','2024-07-25','2024-07-26','2024-07-29')
V03_FIXTURE=[]
for symbol,direction in (('V03PASS',1),('V03REJECT',-1),('V03ZERO',1),('V03UNKNOWN',1),('V03GAP',1)):
    for index,d in enumerate(V03_DATES):
        if symbol=='V03GAP' and d=='2024-07-26':
            continue
        close=10+index if direction>0 else 30-index
        V03_FIXTURE.append(dict(ticker=symbol,date=d,open=close,high=close+1,low=close-1,close=close,
                                volume=0 if symbol=='V03ZERO' and d=='2024-07-29' else 100))
TRUSTED_V03_FIXTURES=frozenset({'V03PASS','V03REJECT','V03ZERO','V03GAP'})

def csv_rows(root,payload):
    mapping=payload['column_mapping']
    with safe_file(root,payload['file_ref']).open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        for key in ('ticker','date','open','high','low','close','volume'):
            if mapping.get(key,key) not in (reader.fieldnames or []): raise Fault('INVALID_CSV','Missing column: '+key)
        for row in reader:
            yield {k:row.get(mapping.get(k,k)) for k in ('ticker','date','open','high','low','close','volume','external_id')}

def fixture_rows(tickers,start,end):
    return [r.copy() for r in FIXTURE+V03_FIXTURE if r['ticker'] in tickers and start<=r['date']<=end]

@dataclass(frozen=True)
class ProviderResult:
    ticker: str
    rows: list
    actions: tuple
    exchange: str
    basis: str
    source: str
    retrieved_at: str
    start: str
    end: str
    metadata: dict
    warnings: tuple


# Exact Yahoo exchange codes confirmed by mocked metadata (NMS also appears in
# v0.3 live acceptance). No fuzzy exchange-name inference.
YAHOO_EXCHANGES = {'NYQ': 'XNYS', 'NMS': 'XNAS', 'NGM': 'XNAS', 'NCM': 'XNAS'}


def yahoo_exchange(symbol, meta):
    if (not isinstance(meta, dict) or meta.get('symbol') != symbol
            or not isinstance(meta.get('exchangeName'), str)
            or meta.get('exchangeName') not in YAHOO_EXCHANGES
            or meta.get('currency') != 'USD' or meta.get('instrumentType') != 'EQUITY'
            or meta.get('exchangeTimezoneName') != 'America/New_York'):
        raise Fault('UNSUPPORTED_IDENTITY', 'Yahoo identity/exchange/currency not verified (NYSE/Nasdaq USD equities only)', 409)
    return YAHOO_EXCHANGES[meta['exchangeName']]


def yahoo_result(symbol, start, end, *, ticker_factory=None, now=None, sleep=time.sleep, action_policy='refuse'):
    """Use the unchanged vendor series; optional actions are diagnostics only."""
    if action_policy not in ACTION_POLICIES:
        raise Fault('INVALID_ACTION_POLICY', 'Unsupported action policy')
    if ticker_factory is None:
        try:
            import yfinance as yf
        except ImportError:
            raise Fault('PROVIDER_UNAVAILABLE','Install the optional Yahoo extra',409) from None
        ticker_factory = yf.Ticker
    now = now or datetime.now(timezone.utc)
    for attempt in range(3):
        try:
            obj = ticker_factory(symbol)
            frame = obj.history(start=start,end=str(date.fromisoformat(end)+timedelta(days=1)),interval='1d',actions=True,auto_adjust=False,back_adjust=False,repair=False,prepost=False,timeout=15,raise_errors=True)
            meta = obj.history_metadata
            break
        except Exception as e:
            name = type(e).__name__
            http_status = getattr(getattr(e,'response',None),'status_code',None)
            if http_status in (401,403):
                raise Fault('PROVIDER_AUTH','Yahoo authorization denied',409) from None
            if name == 'YFRateLimitError' or getattr(getattr(e,'response',None),'status_code',None)==429:
                raise Fault('PROVIDER_RATE_LIMIT','Yahoo rate limited request; retry later',503) from None
            if isinstance(e,(TimeoutError,ConnectionError)) or name in ('Timeout','ConnectTimeout','ReadTimeout','ConnectionError') or http_status in (500,502,503,504):
                if attempt < 2:
                    sleep(2**attempt)
                    continue
                raise Fault('PROVIDER_TRANSIENT','Yahoo transient failure after three attempts',503) from None
            if name in ('YFPricesMissingError','YFTzMissingError'):
                raise Fault('PROVIDER_NO_DATA','Yahoo returned no usable ticker data',409) from None
            raise Fault('PROVIDER_FAILURE','Yahoo request or metadata failed',409) from None
    if not isinstance(frame,pd.DataFrame):
        raise Fault('PROVIDER_SCHEMA','Unexpected Yahoo response type',409)
    if frame.empty:
        raise Fault('PROVIDER_NO_DATA','Yahoo returned no rows for '+symbol,409)
    exchange = yahoo_exchange(symbol, meta)
    required={'Open','High','Low','Close','Volume','Stock Splits','Dividends'}
    if not required.issubset(frame.columns) or not frame.columns.is_unique or not isinstance(frame.index,pd.DatetimeIndex) or frame.index.tz is None or not frame.index.is_unique:
        raise Fault('PROVIDER_SCHEMA','Unexpected Yahoo daily schema or timestamps',409)
    if set(frame.columns) - (required | {'Adj Close', 'Capital Gains'}):
        raise Fault('PROVIDER_SCHEMA', 'Unexpected Yahoo daily field; unsupported action data cannot be ignored', 409)
    expected=sessions(exchange,start,end,now)
    rows=[]; actions=[]
    for idx,row in frame.iterrows():
        local=idx.tz_convert('America/New_York')
        d=str(local.date())
        if local != local.normalize() or d not in expected:
            raise Fault('INVALID_SESSION','Yahoo timestamp outside completed daily sessions',409)
        # Required fields are still validated even on the relaxed path.
        fields = [('Stock Splits', 'split'), ('Dividends', 'dividend')]
        if 'Capital Gains' in frame.columns:
            fields.append(('Capital Gains', 'capital_gain'))
        for col, kind in fields:
            event = reported_action(symbol, d, kind, row[col], action_policy)
            if event is not None:
                actions.append(event)
        rows.append(dict(ticker=symbol,date=d,**{k.lower():row[k] for k in ('Open','High','Low','Close','Volume')}))
    if {r['date'] for r in rows} != set(expected):
        raise Fault('PROVIDER_PARTIAL','Yahoo response missing expected sessions for '+symbol,409)
    warnings = YAHOO_WARNINGS
    if exchange == 'XNAS':
        # Daily regular-session proxy only, not independently verified Nasdaq calendar.
        warnings += ('SHARED_US_REGULAR_SESSION_CALENDAR',)
    if actions:
        warnings += (REPORTED_ACTIONS,)
    return ProviderResult(symbol,rows,tuple(actions),exchange,'vendor_reported_unverified','yahoo',datetime.now(timezone.utc).isoformat(),start,end,
                          {k:meta[k] for k in ('symbol','exchangeName','currency','instrumentType','exchangeTimezoneName')},
                          warnings)


def yahoo_rows(tickers,start,end):
    for symbol in tickers:
        yield from yahoo_result(symbol,start,end).rows
