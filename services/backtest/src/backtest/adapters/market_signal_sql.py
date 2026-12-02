from collections import defaultdict
from ..domain.execution import Fault
from ..domain.events import Bar
from ..domain.quality import validate,research_input

INTERVAL="valid_from_rev <= %(rev)s AND (valid_to_rev IS NULL OR %(rev)s < valid_to_rev)"

class MarketSignalReader:
    def __init__(self,conn):
        self.conn=conn
    def admit(self,p):
        s=self.conn.execute("""SELECT signal_run_id,strategy_version_id,market_revision,universe,start_date,end_date,
            implementation_version,semantics_version,config_hash,input_basis,warnings
            FROM signal_read.signal_runs_v1 WHERE signal_run_id=%s""",(p.signal_run_id,)).fetchone()
        if s is None:
            raise Fault("SIGNAL_RUN_NOT_FOUND","Published signal run not found",404)
        if s["market_revision"]!=p.market_revision:
            raise Fault("REVISION_MISMATCH","Market revision must match signal run")
        if p.start_date<s["start_date"] or p.end_date>s["end_date"]:
            raise Fault("DATE_RANGE_MISMATCH","Dates must be within signal run",422)
        u=s["universe"]
        if not isinstance(u,list) or not 1<=len(u)<=1000 or any(type(x)is not int or x<=0 or x>=2**63 for x in u) or len(set(u))!=len(u):
            raise Fault("INVALID_UNIVERSE","Expected unique explicit instrument IDs (1–1000)")
        d=self.conn.execute("""SELECT revision,manifest_hash,quality_status,provenance
            FROM market_read.published_datasets_v1 WHERE revision=%s""",(p.market_revision,)).fetchone()
        if d is None:
            raise Fault("MARKET_REVISION_NOT_FOUND","Published market revision not found",404)
        manifest = dict(signal=s,market=d,universe=sorted(u))
        if p.execution.research_mode == "price_series":
            manifest.update(research_mode="price_series", instrument_inputs={})
        return manifest
    def batches(self,p,manifest):
        u=manifest["universe"]
        for offset in range(0,len(u),25):
            ids=u[offset:offset+25]
            a=dict(ids=ids,rev=p.market_revision,start=p.start_date,end=p.end_date,signal=p.signal_run_id)
            def read(sql,key="instrument_id"):
                g=defaultdict(list)
                for r in self.conn.execute(sql,a):
                    g[r[key]].append(r)
                return g
            instruments=read("SELECT instrument_id,exchange,currency,instrument_type,listed_on,delisted_on FROM market_read.instruments_v1 WHERE instrument_id=ANY(%(ids)s) AND "+INTERVAL)
            coverage=read("""SELECT instrument_id,action_coverage,action_coverage_start,action_coverage_end,
                price_basis,source,calendar_status,warnings FROM market_read.coverage_v1 WHERE revision=%(rev)s AND instrument_id=ANY(%(ids)s)""")
            bars=read("""SELECT instrument_id,session_date,open,high,low,close,volume,price_basis,source
                FROM market_read.daily_ohlcv_v1 WHERE instrument_id=ANY(%(ids)s) AND session_date BETWEEN %(start)s AND %(end)s AND """+INTERVAL+" ORDER BY instrument_id,session_date")
            actions=read("""SELECT instrument_id,action_type,ex_date FROM market_read.corporate_actions_v1
                WHERE instrument_id=ANY(%(ids)s) AND ex_date BETWEEN %(start)s AND %(end)s AND """+INTERVAL)
            signals=read("""SELECT instrument_id,session_date,entry_signal,exit_signal,data_status,reason FROM signal_read.signals_v1
                WHERE signal_run_id=%(signal)s AND instrument_id=ANY(%(ids)s) AND session_date BETWEEN %(start)s AND %(end)s ORDER BY instrument_id,session_date""")
            a["exchanges"]=sorted({r["exchange"] for group in instruments.values() for r in group})
            sessions=read("""SELECT exchange,session_date FROM market_read.sessions_v1 WHERE exchange=ANY(%(exchanges)s)
                AND session_date BETWEEN %(start)s AND %(end)s AND """+INTERVAL+" ORDER BY exchange,session_date","exchange")
            for id_ in ids:
                ir,cr=instruments[id_],coverage[id_]
                evidence = None
                if p.execution.research_mode == "price_series":
                    evidence = research_input(cr[0] if len(cr)==1 else None, actions[id_], p.start_date, p.end_date)
                    manifest["instrument_inputs"][str(id_)] = evidence
                try:
                    if len(ir)!=1 or len(cr)!=1:
                        raise Fault("MISSING_METADATA","Missing or ambiguous instrument or coverage")
                    inst,cov=ir[0],cr[0]
                    dates=[x["session_date"] for x in sessions[inst["exchange"]]
                        if (inst["listed_on"] is None or x["session_date"]>=inst["listed_on"])
                        and (inst["delisted_on"] is None or x["session_date"]<=inst["delisted_on"])]
                    br=bars[id_]
                    warnings=validate(inst,cov,actions[id_],dates,br,p.start_date,p.end_date,p.execution.research_mode)
                    sr=signals[id_]
                    sig={x["session_date"]:x for x in sr}
                    if len(sig)!=len(sr) or set(sig)!=set(dates):
                        raise Fault("SIGNAL_GRID_MISMATCH","Signal rows must match expected sessions")
                    # S2 data_status describes entry availability, not the independent
                    # exit expression. Warmup/undefined entry may have a known exit;
                    # missing-bar or unrecognized status must never permit a decision.
                    for x in sr:
                        if x["data_status"] == "valid":
                            continue
                        if (x["data_status"] == "unavailable" and x["entry_signal"] is None
                                and x["reason"] in ("warmup", "undefined_expression")):
                            continue
                        if x["entry_signal"] is not None or x["exit_signal"] is not None:
                            raise Fault("INVALID_SIGNAL_STATUS","Nonvalid signal row contains an inconsistent decision")
                    yield id_,([Bar(b["session_date"],b["open"],b["high"],b["low"],b["close"],b["volume"]) for b in br],
                        [sig[d]["entry_signal"] for d in dates],[sig[d]["exit_signal"] for d in dates],warnings,cov["price_basis"]),None
                except Fault as exc:
                    if evidence is not None:
                        evidence["reason"] = exc.code
                    yield id_,None,exc
