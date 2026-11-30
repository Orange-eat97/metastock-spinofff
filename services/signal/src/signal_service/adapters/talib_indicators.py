"""TA-Lib allowlist. No dynamic user dispatch. Call on contiguous finite arrays."""
import numpy as np
import talib

class TalibBackend:
    version = str(talib.__version__)
    core_version = talib.__ta_version__.decode() if isinstance(talib.__ta_version__, bytes) else str(talib.__ta_version__)
    settings = {"compatibility": 0, "unstable_period": 0}
    def __init__(self):
        talib.set_compatibility(0)
        for name in ("EMA", "RSI", "ATR", "ADX", "PLUS_DI", "MINUS_DI"):
            talib.set_unstable_period(name, 0)

    def calculate(self, name, arrays, params):
        x = arrays[0]
        if name == "typical":
            return talib.TYPPRICE(*arrays)
        n = int(params[0])
        if name == "variance":
            return np.zeros_like(x) if n == 1 else talib.VAR(x, timeperiod=n, nbdev=1)
        extra = {"wma":talib.WMA, "trima":talib.TRIMA, "adx":talib.ADX,
                 "plus_di":talib.PLUS_DI, "minus_di":talib.MINUS_DI, "willr":talib.WILLR}
        if name in extra:
            return extra[name](*arrays, timeperiod=n)
        if name in ("aroon_up", "aroon_down"):
            down, up = talib.AROON(*arrays, timeperiod=n)
            return up if name == "aroon_up" else down
        if name in ("stoch_k", "stoch_d"):
            k,d = talib.STOCH(*arrays, fastk_period=n, slowk_period=int(params[1]),
                             slowk_matype=0, slowd_period=int(params[2]), slowd_matype=0)
            return k if name == "stoch_k" else d
        if n == 1 and name in ("sma", "rolling_min", "rolling_max", "rolling_sum", "rolling_std"):
            return np.zeros_like(x) if name == "rolling_std" else x.copy()
        funcs = {"sma": talib.SMA, "ema": talib.EMA, "rsi": talib.RSI, "roc": talib.ROC,
                 "rolling_min": talib.MIN, "rolling_max": talib.MAX,
                 "rolling_sum": talib.SUM, "rolling_std": talib.STDDEV}
        if name in funcs:
            out = funcs[name](x, timeperiod=n)
            if name == "roc" and len(x) > n:
                out[n:][x[:-n] == 0] = np.nan
            return out
        if name == "atr":
            return talib.ATR(*arrays, timeperiod=n)
        if name.startswith("macd_"):
            outputs = talib.MACD(x, fastperiod=n, slowperiod=int(params[1]), signalperiod=int(params[2]))
            return outputs[{"macd_line":0,"macd_signal":1,"macd_hist":2}[name]]
        if name.startswith("bollinger_"):
            outputs = talib.BBANDS(x, timeperiod=n, nbdevup=params[1], nbdevdn=params[1], matype=0)
            return outputs[{"bollinger_upper":0,"bollinger_mid":1,"bollinger_lower":2}[name]]
        raise ValueError("unsupported indicator")
