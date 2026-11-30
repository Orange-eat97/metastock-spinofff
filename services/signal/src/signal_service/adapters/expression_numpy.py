"""Float arrays encode Boolean 0/1 and unknown NaN; separate reason masks.
Reason 0 known, 1 warmup, 2 undefined. Missing current bar is handled at publication.
"""
from dataclasses import dataclass
import numpy as np
from ..domain.ast import canonical
from ..domain.function_spec import SEMANTICS, registry
from .event_numpy import EVENT_NAMES, calculate as calculate_event

@dataclass
class Series:
    values: np.ndarray
    reason: np.ndarray
    kind: str

def lag(x, n):
    out = np.full_like(x, np.nan)
    if n == 0:
        return x.copy()
    if n < len(x):
        out[n:] = x[:-n]
    return out

def make(values, reason, kind):
    values = np.asarray(values, dtype=np.float64).copy()
    valid = np.isfinite(values)
    values[~valid] = np.nan
    return Series(values, np.where(valid, 0, np.maximum(reason, 1)).astype(np.uint8), kind)

def lookback(name, params):
    if name == "typical":
        return 0
    n = int(params[0])
    if name == "adx":
        return 2*n-1
    if name in ("aroon_up", "aroon_down", "plus_di", "minus_di"):
        return n
    if name in ("stoch_k", "stoch_d"):
        return sum(params)-3
    if name.startswith("macd_"):
        return int(params[1])+int(params[2])-2
    return n if name in ("rsi","atr","roc") else n-1

def indicator(backend, name, series, params):
    size = len(series[0].values)
    out = np.full(size, np.nan)
    reason = np.maximum.reduce([s.reason for s in series]).copy()
    good = np.logical_and.reduce([np.isfinite(s.values) for s in series])
    boundaries = np.flatnonzero(np.diff(np.r_[False,good,False]))
    lb = lookback(name, params)
    for start, end in boundaries.reshape(-1, 2):
        reason[start:end] = 2
        reason[start:min(end,start+lb)] = 1
        if end-start > lb:
            out[start:end] = backend.calculate(name, [np.ascontiguousarray(s.values[start:end]) for s in series], params)
    return make(out, reason, "N")

class Evaluator:
    def __init__(self, fields, backend, semantics_version=SEMANTICS):
        self.fields = fields
        self.backend = backend
        self.specs = registry(semantics_version)
        self.size = len(fields["close"])
        self.present = np.logical_and.reduce([np.isfinite(v) for v in fields.values()])
        self.cache = {}
        self.nodes = {}

    def evaluate(self, node, path):
        key = canonical(node)
        # Visit children even when shared, so diagnostic paths remain stable.
        args = [self.evaluate(a, f"{path}.args.{i}") for i,a in enumerate(node.get("args", []))]
        if key not in self.cache:
            computed = self.compute(node,args)
            self.cache[key] = make(np.where(self.present,computed.values,np.nan),np.where(self.present,computed.reason,2),computed.kind)
        result = self.cache[key]
        if result.kind == "B":
            self.nodes[path] = result
        return result

    def compute(self, node, args):
        if "field" in node:
            x = self.fields[node["field"]]
            return make(x, 2, "N")
        if "literal" in node:
            val = node["literal"]
            return make(np.full(self.size, val), 0, "B" if type(val) is bool else "N")
        name = node["call"]
        spec = self.specs[name]
        if spec["backend"] == "talib":
            count = sum(t == "N" for t in spec["arguments"])
            return indicator(self.backend,name,args[:count],[a["literal"] for a in node["args"][count:]])
        if name in EVENT_NAMES:
            return make(*calculate_event(name, args, [a.get("literal") for a in node["args"]]))
        x = args[0].values
        y = args[1].values if len(args)>1 else None
        reason = np.maximum.reduce([s.reason for s in args])
        kind = args[0].kind if name == "lag" else args[1].kind if name == "if_else" else spec["result"]
        if name == "lag":
            n = node["args"][1]["literal"]
            r = lag(args[0].reason.astype(float),n)
            return make(lag(x,n),np.where(np.isnan(r),1,r),kind)
        if name == "if_else":
            known = np.isfinite(x)
            v = np.where(x==1,y,args[2].values)
            r = np.where(x==1,args[1].reason,args[2].reason)
            return make(np.where(known,v,np.nan),np.where(known,r,args[0].reason),kind)
        good = np.logical_and.reduce([np.isfinite(s.values) for s in args])
        if name in ("cross_above","cross_below"):
            xp,yp = lag(x,1),lag(y,1)
            rp = lag(reason.astype(float),1)
            reason = np.maximum(reason,np.where(np.isnan(rp),1,rp))
            good &= np.isfinite(xp)&np.isfinite(yp)
            v = (xp<=yp)&(x>y) if name=="cross_above" else (xp>=yp)&(x<y)
        else:
            unary = {"abs":np.abs, "not":np.logical_not, "cos":np.cos, "sin":np.sin, "sqrt":np.sqrt}
            binary = {"maximum":np.maximum,"minimum":np.minimum,"atan2":np.arctan2,"add":np.add,"sub":np.subtract,"mul":np.multiply,"div":np.divide,
                      "eq":np.equal,"ne":np.not_equal,"lt":np.less,"le":np.less_equal,
                      "gt":np.greater,"ge":np.greater_equal,"and":np.logical_and,"or":np.logical_or}
            with np.errstate(all="ignore"):
                v = unary[name](x) if name in unary else binary[name](x,y)
            reason = np.where(good & ~np.isfinite(v),2,reason)
        return make(np.where(good,v,np.nan),reason,kind)

def scalar(series, i):
    x = series.values[i]
    if not np.isfinite(x):
        return None
    return bool(x) if series.kind=="B" else float(x)
