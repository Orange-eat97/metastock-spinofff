from .ast import digest

def canonical_strategy(payload):
    return {k: payload[k] for k in ("name", "entry", "exit", "outputs", "semantics_version")}

def strategy_hash(payload):
    return digest(canonical_strategy(payload))
