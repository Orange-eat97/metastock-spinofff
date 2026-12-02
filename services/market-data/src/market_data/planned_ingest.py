"""Fetch exactly the frozen per-symbol ranges, without publishing anything."""
from collections import Counter
from datetime import datetime
from .domain import Fault, identity, sessions
from .providers import fixture_rows, yahoo_result, yahoo_exchange
from .action_policy import (ACTION_POLICIES, ActionReport, REPORTED_ACTIONS,
                            reported_action, yahoo_scope_warnings)
from .staging import stage


def execute_plan(plan, *, fixture_fetch=fixture_rows, yahoo_fetch=yahoo_result):
    source, basis = plan['source'], plan['price_basis']
    policy = plan.get('action_policy', 'refuse')
    if policy not in ACTION_POLICIES or (policy == 'allow_reported' and source != 'yahoo'):
        raise Fault('INVALID_ACTION_POLICY', 'Invalid frozen ingestion policy')
    now = datetime.fromisoformat(plan['planned_at'])
    all_bars, scopes, reasons, counts, quality = [], {}, Counter(), {}, {}
    action_report = ActionReport()
    missing = 0
    for spec in plan['symbols']:
        t, ex = spec['ticker'], spec['exchange']
        grid = spec.get('calendar_exchange', ex)
        if ex is None and (source != 'yahoo' or grid != 'XNYS'):
            raise Fault('PROVIDER_IDENTITY_MISMATCH', 'Invalid unresolved exchange plan', 409)
        metadata, warnings, retrieved = None, set(spec.get('prior_provider_warnings', [])), []
        seen_actions = set()
        n = m = 0
        for start,end in spec['ranges']:
            if source=='fixture':
                rows=fixture_fetch([t],start,end)
            else:
                # Old pending plans have a fixed XNYS exchange and no policy;
                # replay them using exactly the original strict behavior.
                kwargs = {'now': now}
                if policy == 'allow_reported':
                    kwargs['action_policy'] = policy
                result=yahoo_fetch(t,start,end,**kwargs)
                if (result.ticker,result.basis,result.source,result.start,result.end)!=(t,basis,source,start,end):
                    raise Fault('PROVIDER_IDENTITY_MISMATCH','Provider result contradicts frozen plan',409)
                resolved = yahoo_exchange(t, result.metadata)
                if result.exchange != resolved or (ex is not None and resolved != ex):
                    raise Fault('PROVIDER_IDENTITY_MISMATCH','Provider exchange contradicts frozen identity',409)
                # A candidate grid must agree exactly with the resolved exchange
                # for the frozen interval; never silently replan on a new grid.
                if sessions(resolved,start,end,now) != sessions(grid,start,end,now):
                    raise Fault('CALENDAR_CHANGE','Resolved exchange disagrees with frozen session grid',409)
                ex = resolved
                if metadata is not None and metadata!=result.metadata:
                    raise Fault('IDENTITY_REVIEW_REQUIRED','Vendor metadata changed within ingestion',409)
                metadata=result.metadata; warnings.update(result.warnings); retrieved.append(result.retrieved_at)
                rows=result.rows
                actual_dates = {r.get('date') for r in rows}
                for event in result.actions:
                    if (not isinstance(event, dict) or event.get('ticker') != t
                            or event.get('session_date') not in actual_dates):
                        raise Fault('PROVIDER_SCHEMA','Invalid reported action identity/session',409)
                    d, kind = event['session_date'], event.get('action_type')
                    checked = reported_action(t, d, kind, event.get('reported_value'), policy)
                    if checked is None or (d, kind) in seen_actions:
                        raise Fault('PROVIDER_SCHEMA','Zero or duplicate reported action',409)
                    seen_actions.add((d, kind)); action_report.add(checked)
                    warnings.add(REPORTED_ACTIONS)
                warnings = set(yahoo_scope_warnings(warnings))
                if ex == 'XNAS':
                    warnings.add('SHARED_US_REGULAR_SESSION_CALENDAR')
            rows=list(rows)
            if any(r.get('ticker')!=t for r in rows):
                raise Fault('PROVIDER_IDENTITY_MISMATCH','Unexpected ticker in provider response',409)
            bars, _, report=stage(rows,ex,source,basis,([t],start,end),now=now)
            # Yahoo's opt-in changes only action eligibility. Structural errors
            # and incomplete data must not reach the partial publication path.
            if source == 'yahoo' and (report['rejected'] or report['missing']):
                raise Fault('PROVIDER_PARTIAL' if not report['rejected'] else 'INVALID_PROVIDER_BAR',
                            'Yahoo range failed canonical bar/session validation',409)
            all_bars.extend(bars); n+=len(bars); m+=report['missing']; reasons.update(report['reasons'])
        if n==0:
            raise Fault('PROVIDER_NO_DATA','No clean provider rows for '+t,409)
        ident = identity({'ticker':t},ex,source)
        key = ident['stable_key']
        scopes[key]=dict(ident,start=spec['start'],end=spec['end'],
                         sessions=sessions(ex,spec['start'],spec['end'],now),source=source,price_basis=basis,
                         provider_metadata=metadata,provider_warnings=sorted(warnings),retrieved_at=retrieved)
        counts[key]=n; missing+=m
        quality[t]=dict(accepted=n,missing_requested=m,ranges=spec['ranges'][:20],range_count=len(spec['ranges']),warnings=sorted(warnings))
        if policy == 'allow_reported':
            scopes[key]['action_policy'] = policy
            scopes[key]['reported_actions'] = action_report.summary(t)
            quality[t]['reported_action_count'] = scopes[key]['reported_actions']['total']
    report=dict(accepted=len(all_bars),rejected=sum(reasons.values()),reasons=dict(reasons),
                missing=missing,per_symbol=counts,requested_symbols=quality,
                planning_parent=plan['parent'],cutoff=plan['cutoff'])
    if policy == 'allow_reported':
        report['action_policy'] = policy
        report['reported_actions'] = action_report.summary()
    return all_bars,scopes,report
