"""Yahoo's reported actions are diagnostics, never an adjustment/accounting ledger."""
from collections import Counter
import math
from .domain import Fault

ACTION_POLICIES = ('refuse', 'allow_reported')
REPORTED_ACTIONS = 'REPORTED_CORPORATE_ACTIONS'
YAHOO_WARNINGS = ('UNKNOWN_ACTION_COVERAGE', 'RETROSPECTIVE',
                  'PROVISIONAL_TICKER_IDENTITY')
ACTION_SAMPLE_LIMIT = 20


def canonical_ingestion_payload(payload):
    """Do not insert the new default into existing v0.3 request hashes."""
    result = dict(payload)
    policy = result.get('action_policy', 'refuse')
    if policy not in ACTION_POLICIES:
        raise Fault('INVALID_ACTION_POLICY', 'Unsupported action policy')
    if policy == 'allow_reported' and result.get('provider') != 'yahoo':
        raise Fault('INVALID_ACTION_POLICY', 'allow_reported is Yahoo-only')
    if policy == 'refuse':
        result.pop('action_policy', None)
    return result


def action_fault(reason, message):
    # Preserve the legacy code; distinguish initial refusal from a changed hash
    # with a machine-readable reason and a safe human message.
    exc = Fault('ACTION_RECONCILIATION_REQUIRED', message, 409)
    exc.error['details']['reason'] = reason
    return exc


def action_value(value):
    try:
        if isinstance(value, bool):
            raise ValueError
        numeric = float(value)
        if not math.isfinite(numeric) or numeric < 0:
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise Fault('PROVIDER_SCHEMA', 'Invalid action field', 409) from None
    return numeric


def reported_action(symbol, session_date, kind, value, policy):
    """Return a nonzero supported event, not a price change or verified action."""
    if policy not in ACTION_POLICIES:
        raise Fault('INVALID_ACTION_POLICY', 'Unsupported action policy')
    v = action_value(value)
    if kind not in ('split', 'dividend', 'capital_gain'):
        raise Fault('PROVIDER_SCHEMA', 'Unsupported action field', 409)
    if not v:
        return None
    if kind == 'capital_gain':
        raise action_fault('unsupported_action_type', 'Yahoo equity history contains unsupported capital gains')
    if policy != 'allow_reported':
        raise action_fault('reported_action_policy_refusal', 'Yahoo history contains corporate actions; publication refused')
    return dict(ticker=symbol, session_date=session_date, action_type=kind, reported_value=v)


class ActionReport:
    """Global per-job sample of at most 20 events, with exact observation counts.

    Counts are of events observed in the non-overlapping fetched ranges, not a
    claim of complete historical action coverage. Samples remain private.
    """
    def __init__(self):
        self.counts = {}
        self.sample = []
        self.total = 0

    def add(self, event):
        self.counts.setdefault(event['ticker'], Counter())[event['action_type']] += 1
        self.total += 1
        if len(self.sample) < ACTION_SAMPLE_LIMIT:
            self.sample.append(event)

    def summary(self, symbol=None):
        counts = self.counts if symbol is None else {symbol: self.counts.get(symbol, Counter())}
        total = sum(sum(c.values()) for c in counts.values())
        sample = [e for e in self.sample if symbol is None or e['ticker'] == symbol]
        return dict(total=total, counts_by_symbol={k: dict(v) for k, v in sorted(counts.items())},
                    sample=sample, truncated=total > len(sample), coverage='unknown')


def yahoo_scope_warnings(current, prior=()):
    """Retain historical reported-action warnings, not stale missing-bar warnings."""
    warnings = set(YAHOO_WARNINGS) | set(current)
    # Retain only the historical provider facts. Lifecycle/missing status is
    # computed separately, not unioned with old coverage blindly.
    warnings.update(set(prior) & (set(YAHOO_WARNINGS) | {REPORTED_ACTIONS, 'SHARED_US_REGULAR_SESSION_CALENDAR'}))
    return sorted(warnings)
