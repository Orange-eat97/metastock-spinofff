"""Pure date resolution and missing-session/reconciliation planning."""
from datetime import date, timedelta, timezone
from .domain import Fault, sessions, digest


def resolve_window(payload, now, years=3):
    if now.tzinfo is None or not 1 <= years <= 30:
        raise Fault('INVALID_PLANNER_CONFIG', 'UTC-aware clock and 1–30 backfill years required')
    today = now.astimezone(timezone.utc).date()
    recent = sessions('XNYS', str(today-timedelta(days=15)), str(today), now)
    if not recent:
        raise Fault('CALENDAR_RANGE', 'No completed session available')
    cutoff = max(recent)
    end = payload.get('end_date') or cutoff
    if end > cutoff:
        raise Fault('INCOMPLETE_RANGE', 'End exceeds last completed session')
    d = date.fromisoformat(end)
    try:
        default = d.replace(year=d.year-years)
    except ValueError:
        default = d.replace(year=d.year-years, day=28)
    start = payload.get('start_date') or str(default)
    if start > end:
        raise Fault('INVALID_RANGE', 'Start exceeds end')
    return start, end, cutoff


def plan_request(payload, parent, known, observed, now, years=3):
    """known: ticker -> coverage metadata; observed: ticker -> existing session set.

    New instruments use candidate XNYS sessions only; Yahoo must independently
    verify its exchange before any result can be staged.
    """
    start, end, cutoff = resolve_window(payload, now, years)
    plans = []
    basis = 'raw_verified' if payload['provider'] == 'fixture' else 'vendor_reported_unverified'
    for symbol in payload['tickers']:
        prior = known.get(symbol)
        if prior and (prior['source'] != payload['provider'] or prior['price_basis'] != basis):
            raise Fault('MIXED_SERIES', 'Existing instrument has a different source or basis', 409)
        if prior and prior['exchange'] != 'XNYS':
            raise Fault('UNSUPPORTED_EXCHANGE', 'Only XNYS provider series are supported', 409)
        lower = (str(prior['start_date']) if payload['mode']=='refresh' and prior and not payload.get('start_date') else start)
        if lower > end:
            raise Fault('INVALID_RANGE', 'Requested end precedes existing coverage')
        days = list(sessions('XNYS', lower, end, now))
        if not days:
            raise Fault('NO_SESSIONS', 'Requested range has no completed sessions')
        needed = set(days)
        if payload['mode']=='refresh' and prior:
            needed = (needed - observed.get(symbol, set())) | set(days[-10:])
        if prior and payload['provider']=='yahoo':
            anchors=sorted(set(days) & observed.get(symbol,set()))
            if not anchors:
                raise Fault('ACTION_RECONCILIATION_REQUIRED','Yahoo extension needs an overlapping historical price anchor; review full history',409)
            # If the gap/new sessions exceed ten days, also reconcile prior known bars.
            if payload['mode']=='refresh':
                needed |= set(anchors[-10:])
        # Coalesce adjacent *sessions*, not calendar days. Split long fetches into 252-session batches.
        ranges = []
        chunk = []
        for d in days:
            if d not in needed or len(chunk)==252:
                if chunk:
                    ranges.append([chunk[0],chunk[-1]])
                    chunk = []
            if d in needed:
                chunk.append(d)
        if chunk:
            ranges.append([chunk[0],chunk[-1]])
        plans.append(dict(ticker=symbol, exchange='XNYS', start=lower, end=end, ranges=ranges))
    return dict(payload, start_date=start, end_date=end, _logical_request=payload,
                _plan=dict(parent=parent, cutoff=cutoff, planned_at=now.isoformat(),
                           source=payload['provider'], price_basis=basis, symbols=plans))


def check_parent(plan, parent):
    if plan is not None and plan['parent'] != parent:
        raise Fault('STALE_PARENT', 'Ingestion plan parent changed; submit a new attempt', 409)


def replay_job(row, logical_payload):
    """Check an existing job before resolving dates or planning a new request."""
    if row is None:
        return None
    if row['request_hash'] != digest(logical_payload):
        raise Fault('IDEMPOTENCY_CONFLICT','Key already used with different payload',409)
    return row
