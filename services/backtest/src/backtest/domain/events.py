from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from uuid import uuid5

@dataclass(frozen=True)
class Bar:
    session: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int

@dataclass
class Result:
    orders: list[dict] = field(default_factory=list)
    fills: list[dict] = field(default_factory=list)
    trades: list[dict] = field(default_factory=list)
    equity: list[dict] = field(default_factory=list)
    final: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

def event_id(run, instrument, kind, seq):
    return uuid5(run,f"{instrument}:{kind}:{seq}")

def money(value):
    with localcontext() as ctx:
        ctx.prec = 60
        d = Decimal(value)
        if not d.is_finite() or abs(d)>=Decimal("1e26"):
            raise ValueError("Invalid monetary output")
        return d.quantize(Decimal("0.000000000001"),rounding=ROUND_HALF_EVEN)

def reconcile(actual, expected):
    a,b=Decimal(str(actual)),Decimal(expected)
    if not a.is_finite() or abs(a-b)>max(Decimal("0.000001"),abs(b)*Decimal("0.000000001")):
        raise ValueError("Backend accounting mismatch")
