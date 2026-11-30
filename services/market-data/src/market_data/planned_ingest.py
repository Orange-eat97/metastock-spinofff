"""Fetch exactly the frozen per-symbol ranges, without publishing anything."""
from collections import Counter
from datetime import datetime
from .domain import Fault, identity, sessions
from .providers import fixture_rows, yahoo_result
from .staging import stage


def execute_plan(plan, *, fixture_fetch=fixture_rows, yahoo_fetch=yahoo_result):
    source, basis = plan['source'], plan['price_basis']
    now = datetime.fromisoformat(plan['planned_at'])
    all_bars, scopes, reasons, counts, quality = [], {}, Counter(), {}, {}
    missing = 0
    for spec in plan['symbols']:
        t, ex = spec['ticker'], spec['exchange']
        ident = identity({'ticker':t},ex,source)
        key = ident['stable_key']
        metadata, warnings, retrieved = None, set(), []
        n = m = 0
        for start,end in spec['ranges']:
            if source=='fixture':
                rows=fixture_fetch([t],start,end)
            else:
                result=yahoo_fetch(t,start,end,now=now)
                if (result.ticker,result.exchange,result.basis,result.source,result.start,result.end)!=(t,ex,basis,source,start,end):
                    raise Fault('PROVIDER_IDENTITY_MISMATCH','Provider result contradicts frozen plan',409)
                if result.actions:
                    raise Fault('ACTION_RECONCILIATION_REQUIRED','Corporate action publication unsupported',409)
                if metadata is not None and metadata!=result.metadata:
                    raise Fault('IDENTITY_REVIEW_REQUIRED','Vendor metadata changed within ingestion',409)
                metadata=result.metadata; warnings.update(result.warnings); retrieved.append(result.retrieved_at)
                rows=result.rows
            rows=list(rows)
            if any(r.get('ticker')!=t for r in rows):
                raise Fault('PROVIDER_IDENTITY_MISMATCH','Unexpected ticker in provider response',409)
            bars, _, report=stage(rows,ex,source,basis,([t],start,end),now=now)
            all_bars.extend(bars); n+=len(bars); m+=report['missing']; reasons.update(report['reasons'])
        # Do not silently succeed for an entirely empty ticker, including a mixed batch.
        if n==0:
            raise Fault('PROVIDER_NO_DATA','No clean provider rows for '+t,409)
        # Coverage scope includes previously published sessions not requested in this refresh.
        scopes[key]=dict(ident,start=spec['start'],end=spec['end'],
                         sessions=sessions(ex,spec['start'],spec['end'],now),source=source,price_basis=basis,
                         provider_metadata=metadata,provider_warnings=sorted(warnings),retrieved_at=retrieved)
        counts[key]=n; missing+=m
        quality[t]=dict(accepted=n,missing_requested=m,ranges=spec['ranges'][:20],range_count=len(spec['ranges']),warnings=sorted(warnings))
    return all_bars,scopes,dict(accepted=len(all_bars),rejected=sum(reasons.values()),reasons=dict(reasons),
                                missing=missing,per_symbol=counts,requested_symbols=quality,
                                planning_parent=plan['parent'],cutoff=plan['cutoff'])
