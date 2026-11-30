from datetime import date
from ..domain.forward import events,aggregate
from ..domain.metrics import metric
from .common import compact,warning_codes


def evaluate(job,reader,repo,heartbeat):
    cfg=job['admitted_config']; start,end=map(date.fromisoformat,cfg['compatibility']['date_range']); horizons=cfg['request']['horizons']; count=event_count=unknown_count=0; basis=set(); missing_calendar=0
    for i,grid,signals,bars,coverage,actions,boundary,delisted in reader.forward_batches(cfg):
        heartbeat(); basis.add(coverage.get('price_basis') or 'unknown')
        if not grid: missing_calendar+=1
        rows,unknown=events(i,grid,signals,bars,coverage,actions,horizons,start,end,boundary,delisted)
        metrics=aggregate(rows,horizons,i)
        if not grid:
            metrics=[metric(m['metric_name'],None,m['unit'],reason='unknown_calendar',instrument=i,horizon=m['horizon_sessions'],unavailable=True) for m in metrics]
        metrics.append(metric('unknown_signal_count',unknown if grid else None,'count',instrument=i,reason='unknown_calendar',unavailable=not grid))
        repo.stage(job['run_id'],metrics,rows); count+=len(metrics); event_count+=len(rows); unknown_count+=unknown
    metrics=repo.forward_summary(job['run_id'],horizons)
    metrics += [metric('unknown_signal_count',unknown_count if not missing_calendar else None,'count',reason='unknown_calendar',unavailable=bool(missing_calendar)),metric('missing_calendar_instrument_count',missing_calendar,'count')]
    repo.stage(job['run_id'],metrics); count+=len(metrics)
    warnings=['DESCRIPTIVE_OVERLAPPING_EVENTS','FIXED_UNIVERSE_RESEARCH','RETROSPECTIVE_DATA','NO_EXECUTION_COSTS']
    if 'vendor_split_adjusted' in basis: warnings.append('HYPOTHETICAL_VENDOR_PRICE_RETURNS')
    if missing_calendar: warnings.append('INCOMPLETE_EVENT_POPULATION')
    # Keep the API compact even at ten horizons; full metrics and evidence remain in SQL.
    names={'event_count','valid_count','unavailable_count','right_censored_count','coverage','mean','hit_rate','unknown_signal_count','missing_calendar_instrument_count'}
    return {'pack':'C','metrics':compact(metrics,names),'scope':'event-weighted, descriptive only','price_bases':sorted(basis),'unknown_count_partial':unknown_count if missing_calendar else None},warning_codes(cfg,*warnings),count,event_count
