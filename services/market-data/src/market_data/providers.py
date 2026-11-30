import csv
from datetime import date,timedelta
from .domain import Fault, safe_file

FIXTURE = [dict(ticker='GOLD',date=d,open=o,high=h,low=l,close=c,volume=100) for d,o,h,l,c in [('2024-07-01',10,11,9,10),('2024-07-02',11,12,10,12),('2024-07-03',13,13,13,13)]]

def csv_rows(root,payload):
    mapping=payload['column_mapping']
    with safe_file(root,payload['file_ref']).open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        for key in ('ticker','date','open','high','low','close','volume'):
            if mapping.get(key,key) not in (reader.fieldnames or []): raise Fault('INVALID_CSV','Missing column: '+key)
        for row in reader:
            yield {k:row.get(mapping.get(k,k)) for k in ('ticker','date','open','high','low','close','volume','external_id')}

def fixture_rows(tickers,start,end):
    return [r.copy() for r in FIXTURE if r['ticker'] in tickers and start<=r['date']<=end]

def yahoo_rows(tickers,start,end):
    try: import yfinance as yf
    except ImportError: raise Fault('PROVIDER_UNAVAILABLE','Install the optional Yahoo extra',409) from None
    for t in tickers:
        try:
            frame=yf.Ticker(t).history(start=start,end=str(date.fromisoformat(end)+timedelta(days=1)),interval='1d',actions=True,auto_adjust=False,back_adjust=False,repair=False,prepost=False,timeout=15,raise_errors=True)
        except Exception: raise Fault('PROVIDER_FAILURE','Yahoo request failed; retry using a new attempt',503) from None
        if frame.empty: continue
        if not {'Open','High','Low','Close','Volume'}.issubset(frame.columns): raise Fault('PROVIDER_SCHEMA','Unexpected Yahoo schema',409)
        for idx,row in frame.iterrows():
            # This prototype refuses action-bearing Yahoo histories rather than silently publishing an unsafe series.
            if row.get('Stock Splits',0) or row.get('Dividends',0): raise Fault('ACTION_RECONCILIATION_REQUIRED','Yahoo history contains corporate actions',409)
            yield dict(ticker=t,date=str(idx.date()),**{k.lower():row[k] for k in ('Open','High','Low','Close','Volume')})
