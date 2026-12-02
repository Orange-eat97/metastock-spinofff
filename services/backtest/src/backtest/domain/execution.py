import json
from hashlib import sha256
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .. import SEMANTICS

ResearchMode = Literal["strict", "price_series"]
EXECUTION_SEMANTICS_BY_MODE = {"strict": SEMANTICS, "price_series": "hypothetical-price-series-1"}

class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

class Execution(Model):
    mode: Literal["independent_long"] = "independent_long"
    initial_cash: Decimal = Field(default=Decimal("10000"), gt=0, max_digits=26, decimal_places=12)
    quantity: int = Field(default=10, strict=True, gt=0, le=2**53-1)
    target_return: Decimal = Field(default=Decimal("0.20"), gt=0)
    use_exit_signal: bool = Field(default=False, strict=True)
    max_holding_sessions: int | None = Field(default=None, strict=True, gt=0)
    commission_fixed: Decimal = Field(default=Decimal("0"), ge=0)
    commission_rate: Decimal = Field(default=Decimal("0"), ge=0)
    slippage_bps: Decimal = Field(default=Decimal("0"), ge=0)
    fill_policy: Literal["next_session_open"] = "next_session_open"
    end_policy: Literal["mark_to_market"] = "mark_to_market"
    research_mode: ResearchMode = "strict"

class Payload(Model):
    signal_run_id: UUID
    market_revision: int = Field(strict=True, gt=0, le=2**63-1)
    start_date: date
    end_date: date
    execution: Execution = Field(default_factory=Execution)

    @model_validator(mode="after")
    def date_range(self):
        if not 0 <= (self.end_date-self.start_date).days <= 3660:
            raise ValueError("Invalid date range (maximum 3660 days)")
        return self

class Envelope(Model):
    request_id: UUID
    idempotency_key: str = Field(min_length=1, max_length=200)
    payload: Payload

def canonical(model):
    obj = model.model_dump(mode="json")
    cfg = obj.get("execution", obj)
    # Keep legacy stored canonical payloads and hashes byte-for-byte compatible.
    if cfg.get("research_mode") == "strict":
        cfg.pop("research_mode")
    for k in ("initial_cash","target_return","commission_fixed","commission_rate","slippage_bps"):
        if k in cfg:
            d = Decimal(cfg[k])
            s = format(d,"f")
            cfg[k] = "0" if not d else s.rstrip("0").rstrip(".") if "." in s else s
    return obj

def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

class Fault(Exception):
    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code, self.status = code, status
    def json(self):
        return dict(code=self.code,message=str(self),details={})

def check_costs(cfg):
    if any((cfg.commission_fixed,cfg.commission_rate,cfg.slippage_bps)):
        raise Fault("UNSUPPORTED_COSTS","Only zero commission and slippage are supported",422)
