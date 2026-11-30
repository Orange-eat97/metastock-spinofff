from ..domain.comparison import validate_comparison
from ..adapters.postgres import hash_json


def evaluate(job,reader,repo,heartbeat):
    p=job['canonical_payload']; runs=repo.evaluation_runs(p['evaluation_run_ids'])
    diff=validate_comparison(runs,p['policy'].get('changed_dimension'))
    # Only compare bounded summary fields; retain lineage and sample counts. No score/rank.
    summary={'pack':runs[0]['pack'],'changed_dimensions':diff,'runs':[]}
    for r in runs:
        m=r['summary'].get('metrics',[])
        # Comparison summary shows sample size/coverage and central tendency, full rows are in SQL.
        selected=[x for x in m if x['name'] in {'coverage','event_count','valid_count','unavailable_count','right_censored_count','mean','hit_rate','match_rate','requested_count','available_count','mean_instrument_return','median_instrument_return','total_closed_trade_count'}]
        summary['runs'].append({'evaluation_run_id':str(r['evaluation_run_id']),'strategy_version_id':r['config']['signal']['strategy_version_id'],'changed_value_hashes':{k:hash_json(r['config']['compatibility'].get(k)) for k in diff},'changed_values':{k:r['config']['compatibility'].get(k) for k in diff if k in {'market_revision','date_range','horizons','execution_semantics','signal_semantics','currency'}},'universe_count':len(r['config']['compatibility']['universe']),'metrics':selected})
    return summary,['DESCRIPTIVE_COMPARISON_NO_RANKING'],0,0
