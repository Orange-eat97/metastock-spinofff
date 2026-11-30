"""Causal explorer-2 stateful operators on the expected-session grid.
No backend fallback: these are explicit registry operations, not substitutes for TA-Lib.
"""
import numpy as np

EVENT_NAMES = frozenset({"cum", "count_true", "recent_event", "bars_since", "value_when", "wilders"})


def segments(known):
    return np.flatnonzero(np.diff(np.r_[False, known, False])).reshape(-1, 2)


def calculate(name, args, literals):
    # Each arg is the engine's typed Series. Literal positions are taken from the
    # validated AST, not the masked/broadcast scalar array.
    condition = args[1] if name == "value_when" else args[0]
    x = condition.values
    out = np.full(len(x), np.nan)
    reason = condition.reason.copy()
    kind = args[2].kind if name == "value_when" else "B" if name == "recent_event" else "N"
    for start, end in segments(np.isfinite(x)):
        values = x[start:end]
        size = end - start
        result = out[start:end]
        why = reason[start:end]
        why[:] = 1  # finite input but no full window or event yet
        if name == "cum":
            with np.errstate(over="ignore", invalid="ignore"):
                result[:] = np.cumsum(values, dtype=np.float64)
            why[:] = 2  # nonfinite accumulation is undefined, not warmup
        elif name in ("count_true", "recent_event"):
            n = literals[1]
            if size >= n:
                cumulative = np.r_[0, np.cumsum(values, dtype=np.int64)]
                counts = cumulative[n:] - cumulative[:-n]
                result[n-1:] = counts > 0 if name == "recent_event" else counts
        elif name == "bars_since":
            index = np.arange(size)
            latest = np.maximum.accumulate(np.where(values == 1, index, -1))
            result[:] = np.where(latest >= 0, index - latest, np.nan)
        elif name == "value_when":
            n = literals[0]
            events = np.flatnonzero(values == 1)
            event_index = np.searchsorted(events, np.arange(size), side="right") - n
            available = event_index >= 0
            selected = start + events[event_index[available]]
            result[available] = args[2].values[selected]
            # A qualifying event with unknown value occupies its position. Never
            # look farther back for a known value. Non-event values are irrelevant.
            why[available] = args[2].reason[selected]
        elif name == "wilders":
            n = literals[1]
            if size >= n:
                # Mean via scaled inputs to reduce risk of overflow in seed sum.
                result[n-1] = np.sum(values[:n] / n)
                alpha = 1 / n
                for i in range(n, size):
                    result[i] = (1-alpha)*result[i-1] + alpha*values[i]
                why[n-1:] = 2
        else:
            raise ValueError("unregistered stateful operator")
    return out, reason, kind
