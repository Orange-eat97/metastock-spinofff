def compact(metrics, names=None):
    """HTTP never returns per-symbol metrics, condition arrays or event rows."""
    return [dict(name=m['metric_name'],horizon_sessions=m['horizon_sessions'],value=m['value'],unit=m['unit'],sample_count=m['sample_count'],status=m['status'],reason=m['reason']) for m in metrics if m['scope_key']=='universe' and (names is None or m['metric_name'] in names)]


def warning_codes(config, *local):
    # Keep full upstream lineage in config; bound API warnings to stable safe codes.
    codes=set(local)
    for k in ('signal','screening','backtest'):
        for w in (config.get(k) or {}).get('warnings',[]):
            if isinstance(w,str): codes.add(w[:100])
            elif isinstance(w,dict) and isinstance(w.get('code'),str): codes.add(w['code'][:100])
    # Required price-series limitations must survive bounded response warnings.
    # The legacy path remains byte-for-byte unchanged.
    if 'PRICE_SERIES_HYPOTHETICAL' in local:
        required=codes & {'PRICE_SERIES_HYPOTHETICAL','CORPORATE_ACTION_ACCOUNTING_NOT_MODELED',
                          'UNKNOWN_ACTION_COVERAGE','REPORTED_CORPORATE_ACTIONS','RETROSPECTIVE_ADJUSTMENT',
                          'RETROSPECTIVE','RETROSPECTIVE_DATA','DESCRIPTIVE_OVERLAPPING_EVENTS',
                          'FIXED_UNIVERSE_RESEARCH','NO_EXECUTION_COSTS','INDEPENDENT_SIMULATIONS',
                          'ANNUALISATION_252','INCOMPLETE_EVENT_POPULATION','PROVISIONAL_TICKER_IDENTITY','DESCRIPTIVE_COMPARISON_NO_RANKING'}
        return sorted(required | set(sorted(codes-required)[:64-len(required)]))
    return sorted(codes)[:64]
