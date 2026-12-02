"""Shared S4 policy interpretation, not a new financial metric definition."""
from .errors import ServiceError

STRICT = 'strict'
PRICE_SERIES = 'price_series'
MODES = (STRICT, PRICE_SERIES)
STRICT_BASES = ('raw_verified', 'vendor_split_adjusted')
PRICE_SERIES_BASES = (*STRICT_BASES, 'vendor_reported_unverified', 'vendor_total_return_adjusted')
SEMANTICS = {STRICT: 'hypothetical-1', PRICE_SERIES: 'hypothetical-price-series-1'}
HYPOTHETICAL_WARNINGS = ('PRICE_SERIES_HYPOTHETICAL', 'CORPORATE_ACTION_ACCOUNTING_NOT_MODELED')


def research_mode(payload):
    if not isinstance(payload, dict):
        raise ServiceError('INVALID_ARTIFACT', 'Invalid research policy configuration', 409)
    mode = payload.get('research_mode', STRICT)
    if mode not in MODES:
        raise ServiceError('INVALID_RESEARCH_MODE', 'Unsupported research mode', 409)
    return mode


def backtest_mode(execution_config, semantics):
    """Trust only the matching producer policy and execution semantics."""
    if not isinstance(execution_config, dict):
        raise ServiceError('INVALID_ARTIFACT', 'Invalid execution configuration', 409)
    mode = research_mode(execution_config)
    if semantics != SEMANTICS[mode]:
        raise ServiceError('INCOMPATIBLE_EXECUTION_SEMANTICS', 'Backtest execution semantics do not match research mode', 409)
    return mode


def evaluation_mode(pack, config):
    if pack == 'A': return None
    if pack == 'C':
        mode = research_mode(config.get('request', {}))
    elif pack == 'B':
        comp = config['compatibility']
        mode = backtest_mode(comp.get('execution_config'), comp.get('execution_semantics'))
        manifest = config.get('backtest')
        if manifest and (manifest.get('execution_config') != comp.get('execution_config') or manifest.get('execution_semantics') != comp.get('execution_semantics')):
            raise ServiceError('INVALID_ARTIFACT', 'Inconsistent execution manifest', 409)
    else:
        raise ServiceError('INVALID_ARTIFACT', 'Unknown evaluation pack', 409)
    if 'research_mode' in config and config['research_mode'] != mode:
        raise ServiceError('INVALID_ARTIFACT', 'Inconsistent evaluation research mode', 409)
    return mode


def canonical_execution(config):
    # Explicit strict and legacy absence are equivalent for comparison only.
    if isinstance(config, dict) and config.get('research_mode') == STRICT:
        return {k: v for k, v in config.items() if k != 'research_mode'}
    return config


def coverage_warnings(coverage, start=None, end=None):
    """Keep producer codes and identify unverified/retrospective inputs."""
    warnings = set()
    for w in coverage.get('warnings', []) or []:
        if isinstance(w, str): warnings.add(w[:100])
        elif isinstance(w, dict) and isinstance(w.get('code'), str): warnings.add(w['code'][:100])
    a, b = coverage.get('action_coverage_start'), coverage.get('action_coverage_end')
    if (coverage.get('action_coverage') != 'verified' or not a or not b
            or (start is not None and str(start) < str(a))
            or (end is not None and str(end) > str(b))):
        warnings.add('UNKNOWN_ACTION_COVERAGE')
    if coverage.get('price_basis') in ('vendor_split_adjusted', 'vendor_total_return_adjusted'):
        warnings.add('RETROSPECTIVE_ADJUSTMENT')
    return warnings


def metric_provenance(config, mode, *, coverage=None, pack):
    """Small per-row provenance; full per-instrument input lineage stays in run config."""
    signal = config.get('signal') or {}
    bt = config.get('backtest') or {}
    comp = config.get('compatibility') or {}
    from .. import __version__
    p = dict(research_mode=mode, metric_set_version='metrics-1',
             market_revision=comp.get('market_revision', signal.get('market_revision')),
             signal_semantics=signal.get('semantics_version'), signal_implementation=signal.get('implementation_version'),
             evaluation_implementation=__version__,
             dataset_manifest_hash=(config.get('dataset') or {}).get('manifest_hash'),
             return_definition=('hypothetical supplied price-series return; not investor total return' if mode==PRICE_SERIES else 'strict hypothetical return'))
    if pack == 'B':
        p.update(execution_semantics=bt.get('execution_semantics'), backtest_implementation=bt.get('implementation_version'))
    if coverage is not None:
        p.update(price_basis=coverage.get('price_basis'), source=coverage.get('source'), action_coverage=coverage.get('action_coverage'))
    else:
        # The complete per-instrument basis/source map is in config.market_inputs;
        # do not duplicate a potentially 1000-instrument map in every metric row.
        p['basis_source_reference'] = 'run.config.market_inputs' if 'market_inputs' in config else 'run.config.compatibility.price_basis'
    return p
