"""Additive provenance for new signal runs, without changing pinned prices."""


def market_provenance(info, instrument_id):
    """Per-symbol metadata from the pinned public coverage row, not latest S1."""
    _, _, _, calendar, warnings, actions, source = info["coverage"][instrument_id]
    return {"source": source, "action_coverage": actions,
            "calendar_status": calendar, "upstream_warnings": list(warnings)}


def signal_warnings(info, basis):
    """Keep legacy warning flags; additionally propagate exact upstream codes."""
    warnings = ["FIXED_UNIVERSE_SURVIVORSHIP_RISK"]
    if any(b in ("vendor_split_adjusted", "vendor_total_return_adjusted",
                 "vendor_reported_unverified") for b in basis.values()):
        warnings.append("RETROSPECTIVE_OR_UNVERIFIED_PRICE_BASIS")
    if any(c[5] != "verified" for c in info["coverage"].values()):
        warnings.append("ACTION_COVERAGE_UNKNOWN")
    upstream = {w for c in info["coverage"].values() for w in c[4]}
    if upstream:
        warnings.append("UPSTREAM_COVERAGE_WARNINGS")
    if info["quality_status"] not in ("valid", "clean", "verified", "ok"):
        warnings.append("UPSTREAM_DATA_QUALITY_CHECK_REQUIRED")
    warnings.extend(sorted(upstream.difference(warnings)))
    return warnings
