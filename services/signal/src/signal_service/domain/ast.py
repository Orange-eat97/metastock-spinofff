"""Structural validation, type checking and canonical JSON."""
import hashlib
import json
import math
import re
from .function_spec import FIELDS, SPECS, SEMANTICS

class Invalid(ValueError):
    def __init__(self, path, message):
        self.path = path
        super().__init__(message)

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)

def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()

def validate_strategy(strategy):
    if strategy.get("semantics_version") != SEMANTICS:
        raise Invalid("semantics_version", "unsupported semantics; use explorer-1")
    count = 0
    def visit(node, path, depth=1):
        nonlocal count
        count += 1
        if count > 256 or depth > 24:
            raise Invalid(path, "AST exceeds 256 nodes or depth 24")
        if not isinstance(node, dict):
            raise Invalid(path, "expected expression object")
        if set(node) == {"field"} and isinstance(node["field"], str) and node["field"] in FIELDS:
            return "N"
        if set(node) == {"literal"}:
            val = node["literal"]
            if type(val) is bool:
                return "B"
            if type(val) in (int, float):
                try:
                    if math.isfinite(val):
                        return "N"
                except OverflowError:
                    pass
            raise Invalid(path, "literal must be finite numeric or Boolean")
        if set(node) != {"call", "args"} or not isinstance(node["call"], str):
            raise Invalid(path, "expected field, literal or call with args")
        name, args = node["call"], node["args"]
        if name not in SPECS:
            raise Invalid(path, "unsupported function; see /v1/functions")
        s = SPECS[name]
        if not isinstance(args, list) or len(args) != len(s["arguments"]):
            raise Invalid(path, "wrong argument count")
        types = []
        generic = None
        for i, (arg, expected) in enumerate(zip(args, s["arguments"])):
            p = f"{path}.args.{i}"
            t = visit(arg, p, depth+1)
            types.append(t)
            if expected == "T":
                if generic is not None and t != generic:
                    raise Invalid(p, "branches must have the same type")
                generic = t
            elif expected in ("I", "L", "P"):
                val = arg.get("literal")
                if expected == "P":
                    if type(val) not in (int, float) or not 0 < val <= 2000:
                        raise Invalid(p, "positive literal multiplier, maximum 2000")
                else:
                    minimum = 0 if expected == "L" else 1
                    if name in ("ema", "rsi", "bollinger_upper", "bollinger_mid", "bollinger_lower") or name.startswith("macd_"):
                        minimum = 2
                    if type(val) is not int or not minimum <= val <= 2000:
                        raise Invalid(p, f"integer literal in [{minimum},2000] required")
            elif t != expected:
                raise Invalid(p, f"expected {expected}")
        if name.startswith("macd_") and args[1]["literal"] >= args[2]["literal"]:
            raise Invalid(path, "MACD fast must be less than slow")
        return generic if s["result"] == "T" else s["result"]
    if visit(strategy.get("entry"), "entry") != "B":
        raise Invalid("entry", "entry must be Boolean")
    if strategy.get("exit") is not None and visit(strategy["exit"], "exit") != "B":
        raise Invalid("exit", "exit must be Boolean")
    types = {}
    for name, node in strategy["outputs"].items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name) or name in ("entry", "exit"):
            raise Invalid("outputs", "unsafe or reserved output name")
        types[name] = visit(node, f"outputs.{name}")
    return types
