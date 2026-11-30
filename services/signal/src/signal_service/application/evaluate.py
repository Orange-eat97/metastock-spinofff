import numpy as np
from ..adapters.expression_numpy import Evaluator, scalar

def evaluate_symbol(strategy, dates, fields, start, end, backend, diagnostics=False):
    evaluator = Evaluator(fields,backend,strategy["semantics_version"])
    entry = evaluator.evaluate(strategy["entry"],"entry")
    exit_ = evaluator.evaluate(strategy["exit"],"exit") if strategy["exit"] is not None else None
    outputs = {k:evaluator.evaluate(v,f"outputs.{k}") for k,v in strategy["outputs"].items()}
    present = np.logical_and.reduce([np.isfinite(v) for v in fields.values()])
    for i, day in enumerate(dates):
        if not start <= day <= end:
            continue
        e = scalar(entry,i) if present[i] else None
        reason = "missing_bar" if not present[i] else ("warmup" if entry.reason[i]==1 else "undefined_expression") if e is None else None
        x = (scalar(exit_,i) if exit_ is not None else False if e is not None else None) if present[i] else None
        row = (day,e,x,"valid" if e is not None else "unavailable",reason,
               {k:scalar(v,i) if present[i] else None for k,v in outputs.items()})
        conditions = []
        if diagnostics:
            for path,v in evaluator.nodes.items():
                val = scalar(v,i) if present[i] else None
                why = None if val is not None else "missing_bar" if not present[i] else "warmup" if v.reason[i]==1 else "undefined_expression"
                conditions.append((path,val,None,"valid" if val is not None else "unavailable",why))
        yield row,conditions
