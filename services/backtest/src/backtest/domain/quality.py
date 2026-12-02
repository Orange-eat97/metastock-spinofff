from collections import Counter
from .execution import Fault, ResearchMode

STRICT_BASES = ("raw_verified", "vendor_split_adjusted")
PRICE_SERIES_BASES = (*STRICT_BASES, "vendor_reported_unverified", "vendor_total_return_adjusted")
PRICE_SERIES_WARNINGS = ("PRICE_SERIES_HYPOTHETICAL", "CORPORATE_ACTION_ACCOUNTING_NOT_MODELED")


def action_coverage_verified(cov, start, end):
    return bool(cov and cov["action_coverage"] == "verified"
                and cov["action_coverage_start"] and cov["action_coverage_end"]
                and cov["action_coverage_start"] <= start and cov["action_coverage_end"] >= end)


def research_input(cov, actions, start, end):
    """Record producer facts, not a verification of corporate action coverage.

    action_count counts published rows in the requested range only. Reported
    provider actions may exist solely in producer warnings, not action rows.
    """
    warnings = list(cov["warnings"]) if cov else []
    basis = cov["price_basis"] if cov else None
    extra = list(PRICE_SERIES_WARNINGS)
    if not action_coverage_verified(cov, start, end):
        extra.append("UNKNOWN_ACTION_COVERAGE")
    if actions:
        extra.append("REPORTED_CORPORATE_ACTIONS")
    if basis in ("vendor_split_adjusted", "vendor_total_return_adjusted"):
        extra.append("FICTITIOUS_VENDOR_PRICE_UNITS")
    if basis in ("vendor_split_adjusted", "vendor_total_return_adjusted") or "RETROSPECTIVE" in warnings:
        extra.append("RETROSPECTIVE_ADJUSTMENT")
    for code in extra:
        if code not in warnings:
            warnings.append(code)
    return dict(price_basis=basis, source=cov["source"] if cov else None,
        action_coverage=cov["action_coverage"] if cov else None,
        action_coverage_start=cov["action_coverage_start"] if cov else None,
        action_coverage_end=cov["action_coverage_end"] if cov else None,
        calendar_status=cov["calendar_status"] if cov else None,
        action_count=len(actions), action_types=dict(sorted(Counter(a["action_type"] for a in actions).items())),
        warnings=warnings)


def publication_warnings(research_mode, manifest, partial):
    """Keep legacy run warnings unchanged, and relaxed run warnings bounded.

    Full original producer warnings remain in per-instrument rows and manifest.
    """
    warnings = ["HYPOTHETICAL_INDEPENDENT_POSITIONS", "FIXED_UNIVERSE_SURVIVORSHIP_RISK"]
    if partial:
        warnings.append("PARTIAL_UNIVERSE")
    if research_mode == "price_series":
        warnings.extend(PRICE_SERIES_WARNINGS)
        applicable = {w for item in manifest["instrument_inputs"].values()
                      for w in item["warnings"] if isinstance(w, str)}
        for code in ("UNKNOWN_ACTION_COVERAGE", "REPORTED_CORPORATE_ACTIONS",
                     "RETROSPECTIVE_ADJUSTMENT", "RETROSPECTIVE", "PROVISIONAL_TICKER_IDENTITY",
                     "FICTITIOUS_VENDOR_PRICE_UNITS"):
            if code in applicable:
                warnings.append(code)
    return warnings

def validate(inst,cov,actions,dates,bars,start,end,research_mode: ResearchMode="strict"):
    if research_mode not in ("strict", "price_series"):
        raise Fault("UNSUPPORTED_RESEARCH_MODE", "Unsupported research mode", 422)
    if not inst or inst["currency"]!="USD" or inst["instrument_type"].lower() not in ("equity","stock","common_stock"):
        raise Fault("UNSUPPORTED_INSTRUMENT","Expected USD equity")
    if inst["exchange"].upper() not in ("NYSE","NASDAQ","XNYS","XNAS","ARCX","NYSE ARCA","XASE","AMEX","BATS","IEX","IEXG","US"):
        raise Fault("UNSUPPORTED_EXCHANGE","Expected US exchange")
    if research_mode == "strict":
        if not cov or cov["action_coverage"]!="verified" or not cov["action_coverage_start"] or not cov["action_coverage_end"] or cov["action_coverage_start"]>start or cov["action_coverage_end"]<end:
            raise Fault("ACTION_COVERAGE_UNKNOWN","Verified action coverage must span interval")
        if actions:
            raise Fault("CORPORATE_ACTION","Corporate action in interval")
    elif not cov:
        raise Fault("MISSING_METADATA", "Missing coverage metadata")
    basis=cov["price_basis"]
    if basis not in (STRICT_BASES if research_mode == "strict" else PRICE_SERIES_BASES):
        raise Fault("UNSUPPORTED_PRICE_BASIS","Unsupported price basis")
    if cov["calendar_status"].lower() not in ("verified","known","complete","valid","ok"):
        raise Fault("CALENDAR_UNVERIFIED","Calendar not verified")
    if not dates or dates!=sorted(set(dates)) or [b["session_date"] for b in bars]!=dates:
        raise Fault("MISSING_SESSION","Expected session grid not complete")
    for b in bars:
        o,h,l,c=(b[k] for k in ("open","high","low","close"))
        if any(not v.is_finite() or v<=0 for v in (o,h,l,c)) or h<max(o,c,l) or l>min(o,c,h) or b["volume"]<0:
            raise Fault("INVALID_BAR","Invalid OHLCV")
        if b["price_basis"]!=basis or b["source"]!=cov["source"]:
            raise Fault("MIXED_BASIS","Inconsistent price basis or source")
        if b["volume"]==0:
            raise Fault("ZERO_VOLUME_UNSUPPORTED","Zero-volume instrument excluded")
    if research_mode == "price_series":
        return research_input(cov, actions, start, end)["warnings"]
    warnings=list(cov["warnings"])
    if basis=="vendor_split_adjusted":
        warnings+=["FICTITIOUS_VENDOR_PRICE_UNITS","RETROSPECTIVE_ADJUSTMENT"]
    return warnings
