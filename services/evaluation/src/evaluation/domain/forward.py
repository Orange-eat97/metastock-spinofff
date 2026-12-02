"""Forward labels on an expected-session grid, never compressed observed bars."""
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from .metrics import metric, ratio, distribution
from .research import STRICT, STRICT_BASES, PRICE_SERIES_BASES, research_mode


def events(instrument, sessions, signals, bars, coverage, actions, horizons, start, end, boundary, delisted=None, *, mode=STRICT):
    research_mode({'research_mode':mode})
    strict = mode == STRICT
    supported_bases = STRICT_BASES if strict else PRICE_SERIES_BASES
    idx = {d:j for j,d in enumerate(sessions)}
    if len(idx)!=len(sessions) or sessions!=sorted(sessions):
        raise ValueError('invalid session grid')
    unknown = sum(signals.get(d) is None for d in sessions if start<=d<=end and (delisted is None or d<=delisted))
    decisions = [j for j,d in enumerate(sessions) if start<=d<=end and signals.get(d) is True]
    prices = np.full((len(sessions),4),np.nan)
    valid = np.zeros(len(sessions),dtype=bool); volumes=np.zeros(len(sessions))
    basis = coverage.get('price_basis')
    source = coverage.get('source')
    for j,d in enumerate(sessions):
        b=bars.get(d)
        if b is None: continue
        try:
            o,h,l,c = (float(b[k]) for k in ('open','high','low','close'))
            volume = float(b['volume'])
        except (KeyError,TypeError,ValueError,OverflowError):
            continue
        prices[j]=o,h,l,c; volumes[j]=volume
        valid[j]=np.all(np.isfinite(prices[j])) and min(o,h,l,c)>0 and h>=max(o,l,c) and l<=min(o,h,c) and np.isfinite(volume) and volume>=0 and volume.is_integer() and not isinstance(b['volume'],bool) and b.get('price_basis')==basis
        # SQL producer rows always declare source; old direct strict fixtures may omit it.
        if not strict or 'source' in coverage or 'source' in b:
            valid[j] &= isinstance(source,str) and bool(source.strip()) and b.get('source')==source
    out=[]
    for h in horizons:
        highs=sliding_window_view(prices[:,1],h).max(axis=1) if len(sessions)>=h else []
        lows=sliding_window_view(prices[:,2],h).min(axis=1) if len(sessions)>=h else []
        complete=sliding_window_view(valid,h).all(axis=1) if len(sessions)>=h else []
        for j in decisions:
            a,b=j+1,j+h
            entry=sessions[a] if a<len(sessions) else None
            endpoint=sessions[b] if b<len(sessions) else None
            ep=prices[a,0] if entry and valid[a] else None
            xp=prices[b,3] if endpoint and valid[b] else None
            status,reason='unavailable',None
            if delisted is not None and ((endpoint is not None and endpoint>delisted) or (endpoint is None and boundary is not None and delisted<=boundary)): reason='delisted'
            elif coverage.get('calendar_status') not in ('verified','complete','known'): reason='unknown_calendar'
            elif boundary is None: reason='missing_coverage_boundary'
            elif endpoint is None and (not sessions or sessions[-1]<boundary): reason='incomplete_calendar'
            elif endpoint is None or endpoint>boundary: status,reason='right_censored','beyond_revision_boundary'
            elif basis not in supported_bases: reason='unsupported_price_basis'
            elif strict and (coverage.get('action_coverage')!='verified' or not coverage.get('action_coverage_start') or not coverage.get('action_coverage_end') or not coverage['action_coverage_start']<=entry<=endpoint<=coverage['action_coverage_end']): reason='unknown_action_coverage'
            elif strict and any(entry<=d<=endpoint for d in actions): reason='corporate_action'
            elif not complete[a]: reason='missing_or_invalid_bar'
            elif volumes[a]==0: reason='zero_volume_entry'
            else: status='valid'
            ret=mfe=mae=None
            if status=='valid':
                ret=float(xp/ep-1); mfe=float(highs[a]/ep-1); mae=float(lows[a]/ep-1)
                if not all(np.isfinite(x) for x in (ret,mfe,mae)): status,reason='unavailable','non_finite'; ret=mfe=mae=None
            out.append(dict(instrument_id=instrument,signal_session=sessions[j],horizon_sessions=h,entry_session=entry,endpoint_session=endpoint,entry_price=None if ep is None else bars[entry]['open'],endpoint_price=None if xp is None else bars[endpoint]['close'],return_fraction=ret,mfe_fraction=mfe,mae_fraction=mae,status=status,reason=reason))
    return out,unknown


def aggregate(rows, horizons, instrument=None):
    out=[]
    for h in horizons:
        group=[r for r in rows if r['horizon_sessions']==h]; good=[r for r in group if r['status']=='valid']; n=len(good); count=len(group)
        def m(k,v,unit='fraction',sample=n,reason='zero_denominator'):
            return metric(k,v,unit,sample,reason,instrument=instrument,horizon=h)
        out += [m('event_count',count,'count',count),m('valid_count',n,'count',count),m('unavailable_count',sum(r['status']=='unavailable' for r in group),'count',count),m('right_censored_count',sum(r['status']=='right_censored' for r in group),'count',count),m('coverage',ratio(n,count),sample=count)]
        values=[r['return_fraction'] for r in good]
        out += [m(k,v) for k,v in distribution(values).items()]
        out += [m('sample_std',np.std(values,ddof=1) if n>=2 else None,reason='insufficient_observations'),m('hit_rate',ratio(sum(v>0 for v in values),n)),m('mean_mfe',np.mean([r['mfe_fraction'] for r in good]) if n else None),m('mean_mae',np.mean([r['mae_fraction'] for r in good]) if n else None)]
    return out
