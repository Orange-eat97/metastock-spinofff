from datetime import date
from statistics import mean
from ..domain.forward import events,aggregate
from ..domain.metrics import metric
from ..domain.research import PRICE_SERIES, HYPOTHETICAL_WARNINGS, evaluation_mode, coverage_warnings, metric_provenance
from .common import compact,warning_codes


def evaluate(job,reader,repo,heartbeat):
    cfg=job['admitted_config']; start,end=map(date.fromisoformat,cfg['compatibility']['date_range']); horizons=cfg['request']['horizons']; count=event_count=unknown_count=0; basis=set(); missing_calendar=0
    mode=evaluation_mode('C',cfg); relaxed=mode==PRICE_SERIES
    local_warnings=set(HYPOTHETICAL_WARNINGS) if relaxed else set()
    instrument_means={h:[] for h in horizons}
    for i,grid,signals,bars,coverage,actions,boundary,delisted in reader.forward_batches(cfg):
        heartbeat(); basis.add(coverage.get('price_basis') or 'unknown')
        if not grid: missing_calendar+=1
        rows,unknown=events(i,grid,signals,bars,coverage,actions,horizons,start,end,boundary,delisted,mode=mode)
        metrics=aggregate(rows,horizons,i)
        if not grid:
            metrics=[metric(m['metric_name'],None,m['unit'],reason='unknown_calendar',instrument=i,horizon=m['horizon_sessions'],unavailable=True) for m in metrics]
        metrics.append(metric('unknown_signal_count',unknown if grid else None,'count',instrument=i,reason='unknown_calendar',unavailable=not grid))
        if relaxed:
            # Warning range covers the decision-to-label window, without treating
            # right-censored dates as observed prices.
            windows=[r for r in rows if r['status']=='valid']
            a=min((r['entry_session'] for r in windows),default=start)
            b=max((r['endpoint_session'] for r in windows),default=end)
            codes=coverage_warnings(coverage,a,b)
            if actions: codes.add('REPORTED_CORPORATE_ACTIONS')
            local_warnings.update(codes)
            provenance=metric_provenance(cfg,mode,coverage=coverage,pack='C') | {'warnings':sorted(codes|set(HYPOTHETICAL_WARNINGS))}
            for m in metrics:
                m['provenance']=provenance
                if m['metric_name']=='mean' and m['value'] is not None:
                    instrument_means[m['horizon_sessions']].append(m['value'])
        repo.stage(job['run_id'],metrics,rows); count+=len(metrics); event_count+=len(rows); unknown_count+=unknown
    metrics=repo.forward_summary(job['run_id'],horizons)
    metrics += [metric('unknown_signal_count',unknown_count if not missing_calendar else None,'count',reason='unknown_calendar',unavailable=bool(missing_calendar)),metric('missing_calendar_instrument_count',missing_calendar,'count')]
    if relaxed:
        # A descriptive equal-instrument mean of valid instrument means; the
        # existing universe `mean` remains event weighted, not a portfolio.
        for h,values in instrument_means.items():
            metrics.append(metric('mean_instrument_return',mean(values) if values else None,n=len(values),reason='zero_denominator',horizon=h))
        provenance=metric_provenance(cfg,mode,pack='C') | {'warnings':sorted(local_warnings)}
        for m in metrics: m['provenance']=provenance
    repo.stage(job['run_id'],metrics); count+=len(metrics)
    warnings=['DESCRIPTIVE_OVERLAPPING_EVENTS','FIXED_UNIVERSE_RESEARCH','RETROSPECTIVE_DATA','NO_EXECUTION_COSTS']
    if 'vendor_split_adjusted' in basis: warnings.append('HYPOTHETICAL_VENDOR_PRICE_RETURNS')
    if missing_calendar: warnings.append('INCOMPLETE_EVENT_POPULATION')
    # Keep the API compact even at ten horizons; full metrics and evidence remain in SQL.
    names={'event_count','valid_count','unavailable_count','right_censored_count','coverage','mean','hit_rate','unknown_signal_count','missing_calendar_instrument_count'}
    if relaxed: names.add('mean_instrument_return')
    summary={'pack':'C','metrics':compact(metrics,names),'scope':'event-weighted, descriptive only','price_bases':sorted(basis),'unknown_count_partial':unknown_count if missing_calendar else None}
    if relaxed:
        summary.update(research_mode=mode,return_definition='hypothetical supplied price-series return; not investor total return',instrument_mean_definition='equal weight per instrument with at least one valid event')
    return summary,warning_codes(cfg,*warnings,*sorted(local_warnings)),count,event_count
