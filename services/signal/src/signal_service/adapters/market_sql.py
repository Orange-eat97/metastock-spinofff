"""Only published S1 views. Revision interval membership is mandatory."""
from collections import defaultdict
import numpy as np
from ..domain.errors import ServiceError

INTERVAL = "valid_from_rev <= %s AND (valid_to_rev IS NULL OR %s < valid_to_rev)"
FIELDS = ("open","high","low","close","volume")

class MarketSQL:
    def __init__(self, conn, batch_size=32):
        self.conn=conn
        self.batch_size=batch_size

    def check(self, revision, instruments):
        dataset=self.conn.execute(
            "SELECT published_at, quality_status FROM market_read.published_datasets_v1 WHERE revision=%s",
            (revision,)).fetchone()
        if not dataset:
            raise ServiceError("REVISION_NOT_FOUND","published market revision not found",404)
        metadata=self.conn.execute(
            "SELECT instrument_id,exchange,listed_on,delisted_on,currency,instrument_type "
            "FROM market_read.instruments_v1 WHERE instrument_id=ANY(%s) AND "+INTERVAL+" ORDER BY instrument_id",
            (instruments,revision,revision)).fetchall()
        if len(metadata)!=len(instruments) or {r[0] for r in metadata}!=set(instruments):
            raise ServiceError("INSTRUMENT_NOT_FOUND","unknown instrument at pinned revision",404)
        coverage=self.conn.execute(
            "SELECT instrument_id,start_date,end_date,price_basis,calendar_status,warnings,action_coverage,source "
            "FROM market_read.coverage_v1 WHERE revision=%s AND instrument_id=ANY(%s) ORDER BY instrument_id",
            (revision,instruments)).fetchall()
        if len(coverage)!=len(instruments) or {r[0] for r in coverage}!=set(instruments):
            raise ServiceError("COVERAGE_UNAVAILABLE","coverage metadata missing",409)
        # Source and warnings are part of the published S1 contract. Reject
        # malformed metadata rather than silently losing provenance.
        if any(not isinstance(r[7], str) or not r[7] or
               not isinstance(r[5], list) or any(not isinstance(w, str) or not w for w in r[5])
               for r in coverage):
            raise ServiceError("INCONSISTENT_MARKET_DATA","invalid source or coverage warnings",409)
        if any(r[4]!="USD" for r in metadata):
            raise ServiceError("UNSUPPORTED_CURRENCY","only USD supported",409)
        return {"published_at":dataset[0],"quality_status":dataset[1],"metadata":{r[0]:r[1:] for r in metadata},
                "coverage":{r[0]:r[1:] for r in coverage}}

    def exact_session(self, revision, exchanges, day, published_at):
        return self.conn.execute(
            "SELECT 1 FROM market_read.sessions_v1 WHERE exchange=ANY(%s) AND session_date=%s AND close_at<=%s AND "+INTERVAL+" LIMIT 1",
            (sorted(set(exchanges)),day,published_at,revision,revision)).fetchone() is not None

    def batches(self, revision, instruments, start, end, info=None):
        info=info or self.check(revision,instruments)
        for offset in range(0,len(instruments),self.batch_size):
            ids=instruments[offset:offset+self.batch_size]
            # Start at earliest published applicable coverage, not requested output start.
            starts={i:min(start,info["coverage"][i][0] or start) for i in ids}
            minimum=min(starts.values())
            exchanges=sorted({info["metadata"][i][0] for i in ids})
            calendar=defaultdict(list)
            for exchange,day in self.conn.execute(
                "SELECT exchange,session_date FROM market_read.sessions_v1 "
                "WHERE exchange=ANY(%s) AND session_date BETWEEN %s AND %s AND close_at<=%s AND "+INTERVAL+
                " ORDER BY exchange,session_date",
                (exchanges,minimum,end,info["published_at"],revision,revision)):
                calendar[exchange].append(day)
            bars=defaultdict(dict)
            for i,day,o,h,l,c,v,basis,source in self.conn.execute(
                "SELECT instrument_id,session_date,open,high,low,close,volume,price_basis,source "
                "FROM market_read.daily_ohlcv_v1 WHERE instrument_id=ANY(%s) AND session_date BETWEEN %s AND %s AND "+INTERVAL+
                " ORDER BY instrument_id,session_date",(ids,minimum,end,revision,revision)):
                if (day in bars[i] or basis!=info["coverage"][i][2]
                        or source!=info["coverage"][i][6]):
                    raise ServiceError("INCONSISTENT_MARKET_DATA","duplicate bar or inconsistent source/basis",409)
                bars[i][day]=(o,h,l,c,v)
            batch=[]
            for i in ids:
                exchange,listed,delisted,_,_=info["metadata"][i]
                if len(calendar[exchange])!=len(set(calendar[exchange])):
                    raise ServiceError("INCONSISTENT_CALENDAR","duplicate expected session",409)
                if str(info["coverage"][i][3]).lower() in ("unknown","missing","unavailable"):
                    raise ServiceError("CALENDAR_UNAVAILABLE","expected-session calendar is unknown",409)
                dates=[d for d in calendar[exchange] if d>=starts[i] and (listed is None or d>=listed) and (delisted is None or d<=delisted)]
                # Missing bars stay on the expected-session grid; no forward fill.
                data=np.full((len(dates),5),np.nan)
                for j,d in enumerate(dates):
                    if d in bars[i]:
                        values=np.array(bars[i][d],dtype=float)
                        if not np.isfinite(values).all() or (values[:4]<=0).any() or values[4]<0 or values[1]<max(values[0],values[2],values[3]) or values[2]>min(values[0],values[1],values[3]):
                            raise ServiceError("INVALID_MARKET_BAR","published bar violates numeric contract",409)
                        data[j]=values
                batch.append((i,dates,{f:data[:,j] for j,f in enumerate(FIELDS)}))
            yield batch
