from .errors import ServiceError
from .research import evaluation_mode, canonical_execution

DIMENSIONS = ('market_revision', 'universe', 'date_range', 'horizons', 'price_basis', 'execution_config', 'execution_semantics', 'signal_semantics', 'currency')


def validate_comparison(runs, changed=None):
    if len(runs)<2:
        raise ServiceError('INVALID_COMPARISON','At least two runs are required')
    first=runs[0]
    if any((r['pack'],r['metric_set_version']) != (first['pack'],first['metric_set_version']) for r in runs):
        raise ServiceError('INCOMPATIBLE_COMPARISON','Pack and metric version must match',409)
    def mode(run):
        return evaluation_mode(run['pack'],run['config'])
    if any(mode(r)!=mode(first) for r in runs[1:]):
        raise ServiceError('INCOMPATIBLE_COMPARISON','Research modes must match',409,{'differences':['research_mode']})
    def value(run,k):
        v=run['config']['compatibility'].get(k)
        return canonical_execution(v) if k=='execution_config' and run['pack']=='B' else v
    diff=[k for k in DIMENSIONS if any(value(r,k)!=value(first,k) for r in runs[1:])]
    if diff != ([] if changed is None else [changed]):
        raise ServiceError('INCOMPATIBLE_COMPARISON','Comparison dimensions do not match declared policy',409,{'differences':diff})
    return diff
