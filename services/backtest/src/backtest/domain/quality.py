from .execution import Fault

def validate(inst,cov,actions,dates,bars,start,end):
    if not inst or inst["currency"]!="USD" or inst["instrument_type"].lower() not in ("equity","stock","common_stock"):
        raise Fault("UNSUPPORTED_INSTRUMENT","Expected USD equity")
    if inst["exchange"].upper() not in ("NYSE","NASDAQ","XNYS","XNAS","ARCX","NYSE ARCA","XASE","AMEX","BATS","IEX","IEXG","US"):
        raise Fault("UNSUPPORTED_EXCHANGE","Expected US exchange")
    if not cov or cov["action_coverage"]!="verified" or not cov["action_coverage_start"] or not cov["action_coverage_end"] or cov["action_coverage_start"]>start or cov["action_coverage_end"]<end:
        raise Fault("ACTION_COVERAGE_UNKNOWN","Verified action coverage must span interval")
    if actions:
        raise Fault("CORPORATE_ACTION","Corporate action in interval")
    basis=cov["price_basis"]
    if basis not in ("raw_verified","vendor_split_adjusted"):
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
    warnings=list(cov["warnings"])
    if basis=="vendor_split_adjusted":
        warnings+=["FICTITIOUS_VENDOR_PRICE_UNITS","RETROSPECTIVE_ADJUSTMENT"]
    return warnings
