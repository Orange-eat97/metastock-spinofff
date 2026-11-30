"""Versioned allowlist. N/B are numeric/Boolean; I/P are integer/positive literals."""
SEMANTICS = "explorer-1"
FIELDS = ("open", "high", "low", "close", "volume")
SPECS = {}
def spec(names, args, result="N", lookback="0", backend="numpy", outputs=("value",)):
    for name in names.split():
        SPECS[name] = dict(name=name, aliases=[], arguments=args.split(), result=result,
                           output_fields=list(outputs), lookback=lookback, backend=backend,
                           causal=True, semantics_version=SEMANTICS, scalar_broadcast=True)
spec("add sub mul div", "N N")
spec("abs", "N")
spec("eq ne lt le gt ge", "N N", "B")
spec("and or", "B B", "B")
spec("not", "B", "B")
spec("if_else", "B T T", "T")
spec("lag", "T L", "T", "lag")
spec("cross_above cross_below", "N N", "B", "1")
spec("sma ema rolling_min rolling_max rolling_sum rolling_std", "N I", lookback="period-1", backend="talib")
spec("rsi roc", "N I", lookback="period", backend="talib")
spec("atr", "N N N I", lookback="period", backend="talib")
spec("macd_line macd_signal macd_hist", "N I I I", lookback="slow+signal-2", backend="talib",
     outputs=("line", "signal", "hist"))
spec("bollinger_upper bollinger_mid bollinger_lower", "N I P", lookback="period-1", backend="talib",
     outputs=("upper", "mid", "lower"))
