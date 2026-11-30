from ..domain.metrics import backtest, distribution, metric
from .common import compact,warning_codes


def evaluate(job,reader,repo,heartbeat):
    cfg=job['admitted_config']; valid=unavailable=closed=count=0; returns=[]
    for result,equity,trades,native in reader.backtest_batches(cfg):
        heartbeat()
        metrics=backtest(result,equity,trades)
        if result['status']=='succeeded':
            valid+=1; closed+=len(trades)
            returns.append(next(m['value'] for m in metrics if m['metric_name']=='total_return'))
        else: unavailable+=1
        for n in native:
            value=n['value'] if n['status']=='ok' and result['status']=='succeeded' else None
            row=metric('backend.'+n['metric_name'],value,n['unit'],reason=n.get('reason') or 'missing_input',instrument=result['instrument_id'],unavailable=n['status']=='not_available' or result['status']!='succeeded')
            row['provenance']={'backend_version':n['backend_version'],'definition':'Backend-native statistic; original unit; not canonical metrics-1'}
            metrics.append(row)
        repo.stage(job['run_id'],metrics); count+=len(metrics)
    summary_metrics=[metric('valid_count',valid,'count',valid+unavailable),metric('unavailable_count',unavailable,'count',valid+unavailable),metric('total_closed_trade_count',closed if valid else None,'count',valid,reason='missing_input',unavailable=not valid)]
    summary_metrics += [metric(k+'_instrument_return',v,n=valid,reason='missing_input',unavailable=not valid) for k,v in distribution(returns).items()]
    repo.stage(job['run_id'],summary_metrics); count+=len(summary_metrics)
    return {'pack':'B','metrics':compact(summary_metrics),'scope':'independent simulations, not a portfolio','annualisation_sessions':252,'risk_free_rate':0},warning_codes(cfg,'INDEPENDENT_SIMULATIONS','ANNUALISATION_252','FIXED_UNIVERSE_RESEARCH'),count,0
