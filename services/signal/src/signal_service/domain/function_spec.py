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

# The original registry remains byte-for-byte equivalent at the public boundary.
SEMANTICS_V2 = "explorer-2"
SEMANTICS_VERSIONS = (SEMANTICS, SEMANTICS_V2)
from copy import deepcopy
V2_SPECS = deepcopy(SPECS)
for name, item in V2_SPECS.items():
    item.update(semantics_version=SEMANTICS_V2, unit="input-dependent",
                initialization="finite contiguous input; full applicable history")
    if item["result"] == "B":
        item["unit"] = "boolean"
    if name == "rolling_std":
        item["unit"] = "input_unit (population ddof=0)"
    if name == "roc":
        item["unit"] = "percentage_points"
    if name == "rsi":
        item["unit"] = "index_0_100"
    if name in ("ema", "rsi", "atr") or name.startswith("macd_"):
        item["initialization"] = "TA-Lib recursive seed; full contiguous history"
    if name.startswith("macd_"):
        item["lookback"] = "slow+signal-2"
    if name == "lag":
        item["lookback"] = "lag expected sessions"

def v2(name, args, *, result="N", lookback="0", backend="numpy", unit="input-dependent",
       alias=None, outputs=("value",), initialization="finite contiguous input", minimums=None):
    V2_SPECS[name] = dict(name=name, aliases=[alias] if alias else [], arguments=args.split(),
        result=result, output_fields=list(outputs), lookback=lookback, backend=backend,
        causal=True, semantics_version=SEMANTICS_V2, scalar_broadcast=True, unit=unit,
        initialization=initialization, minimums=minimums or {})

for name, alias in (("wma", "Mov"), ("trima", "Mov"), ("variance", "Var")):
    v2(name, "N I", backend="talib", lookback="period-1", alias=alias,
       minimums={1:2} if name != "variance" else {},
       unit="input_squared" if name == "variance" else "input-dependent")
for name, alias in (("adx", "ADX"), ("plus_di", "PDI"), ("minus_di", "MDI")):
    v2(name, "N N N I", backend="talib", lookback="2*period-1" if name == "adx" else "period",
       alias=alias, unit="index_0_100", minimums={3:2}, initialization="TA-Lib recursive seed; full contiguous history")
for name, alias in (("aroon_up", "AroonUp"), ("aroon_down", "AroonDown")):
    v2(name, "N N I", backend="talib", lookback="period", alias=alias,
       unit="index_0_100", minimums={2:2}, outputs=("down", "up"))
for name in ("stoch_k", "stoch_d"):
    v2(name, "N N N I I I", backend="talib", lookback="fast_k+slow_k+slow_d-3",
       alias="Stoch", unit="index_0_100", outputs=("slow_k", "slow_d"))
v2("willr", "N N N I", backend="talib", lookback="period-1", alias="WillR", unit="index_minus100_0", minimums={3:2})
v2("typical", "N N N", backend="talib", alias="Typical", unit="price")
for name, alias in (("cos", "Cos"), ("sin", "Sin"), ("sqrt", "Sqrt")):
    v2(name, "N", alias=alias, unit="dimensionless (radian input)" if name != "sqrt" else "sqrt(input_unit)")
v2("atan2", "N N", alias="Atan", unit="radians (y,x)")
for name, alias in (("maximum", "Max"), ("minimum", "Min")):
    v2(name, "N N", alias=alias)
v2("cum", "N", alias="Cum", lookback="full segment", initialization="reset on unknown input")
v2("count_true", "B I", alias="Sum", unit="count", lookback="period-1")
v2("recent_event", "B I", alias="Alert", result="B", unit="boolean", lookback="period-1")
v2("bars_since", "B", alias="BarsSince", unit="sessions", lookback="full segment", initialization="unknown until first event; reset on unknown condition")
v2("value_when", "I B T", alias="ValueWhen", result="T", lookback="full segment", initialization="n-th latest true event; reset on unknown condition; selected unknown value retained")
v2("wilders", "N I", alias="Wilders", lookback="period-1", initialization="first n mean, then alpha=1/n; reset on unknown input")

# Aliases document translation targets only; the evaluator accepts canonical names.
for name, alias in {"rsi":"RSI", "sma":"Mov", "ema":"Mov", "cross_above":"Cross",
        "lag":"Ref", "rolling_max":"HHV", "rolling_min":"LLV", "if_else":"If", "abs":"Abs",
        "rolling_sum":"Sum", "roc":"ROC", "atr":"ATR", "rolling_std":"Stdev",
        "bollinger_upper":"BBandTop", "bollinger_lower":"BBandBot",
        "macd_line":"MACD", "macd_signal":"MACD", "macd_hist":"MACD"}.items():
    V2_SPECS[name]["aliases"] = [alias]
REGISTRIES = {SEMANTICS: SPECS, SEMANTICS_V2: V2_SPECS}

def registry(version):
    return REGISTRIES[version]

def period_minimum(name, index, arg_type, spec):
    if arg_type == "L":
        return 0
    if name in ("ema", "rsi", "bollinger_upper", "bollinger_mid", "bollinger_lower") or name.startswith("macd_"):
        return 2
    return spec.get("minimums", {}).get(index, 1)
