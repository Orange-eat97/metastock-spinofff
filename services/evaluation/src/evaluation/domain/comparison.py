from .errors import ServiceError

DIMENSIONS = ('market_revision', 'universe', 'date_range', 'horizons', 'price_basis', 'execution_config', 'execution_semantics', 'signal_semantics', 'currency')


def validate_comparison(runs, changed=None):
    if len(runs)<2:
        raise ServiceError('INVALID_COMPARISON','At least two runs are required')
    first=runs[0]
    if any((r['pack'],r['metric_set_version']) != (first['pack'],first['metric_set_version']) for r in runs):
        raise ServiceError('INCOMPATIBLE_COMPARISON','Pack and metric version must match',409)
    diff=[k for k in DIMENSIONS if any(r['config']['compatibility'].get(k)!=first['config']['compatibility'].get(k) for r in runs[1:])]
    if diff != ([] if changed is None else [changed]):
        raise ServiceError('INCOMPATIBLE_COMPARISON','Comparison dimensions do not match declared policy',409,{'differences':diff})
    return diff
