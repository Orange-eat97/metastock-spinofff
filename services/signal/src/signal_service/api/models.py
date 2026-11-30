from datetime import date
from typing import Any, Generic, TypeVar, Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator
from ..domain.ast import validate_strategy,Invalid

class StrictModel(BaseModel):
    model_config=ConfigDict(extra="forbid")

class Strategy(StrictModel):
    strategy_id: UUID | None = None
    name: Annotated[StrictStr,Field(min_length=1,max_length=120)]
    entry: dict[str,Any]
    exit: dict[str,Any] | None = None
    outputs: dict[str,dict[str,Any]] = Field(default_factory=dict,max_length=64)
    semantics_version: Literal["explorer-1", "explorer-2"]

class Signals(StrictModel):
    strategy_version_id: UUID
    market_revision: Annotated[StrictInt,Field(gt=0,le=9223372036854775807)]
    instrument_ids: list[Annotated[StrictInt,Field(gt=0,le=9223372036854775807)]] = Field(min_length=1,max_length=1000)
    start_date: date
    end_date: date
    diagnostics: StrictBool=False
    @field_validator("instrument_ids")
    @classmethod
    def normalize(cls,v):
        return sorted(set(v))
    @field_validator("start_date","end_date",mode="before")
    @classmethod
    def iso_day(cls,v):
        if not isinstance(v,str) or len(v)!=10 or date.fromisoformat(v).isoformat()!=v:
            raise ValueError("date must be YYYY-MM-DD")
        return v
    @model_validator(mode="after")
    def range_valid(self):
        if not 0 <= (self.end_date-self.start_date).days <= 3660:
            raise ValueError("invalid date range; maximum 3660 days")
        return self

class Screening(StrictModel):
    signal_run_id: UUID
    as_of: date
    sort_output: Annotated[StrictStr,Field(min_length=1,max_length=64)] | None=None
    descending: StrictBool=False
    @field_validator("as_of",mode="before")
    @classmethod
    def iso_day(cls,v):
        return Signals.iso_day(v)

T=TypeVar("T")
class Command(StrictModel,Generic[T]):
    request_id: UUID
    idempotency_key: Annotated[StrictStr,Field(min_length=1,max_length=128)]
    payload: T

class Error(StrictModel):
    code: str
    message: str
    details: dict[str,Any]

class Run(StrictModel):
    run_id: UUID
    status: Literal["pending","running","succeeded","failed"]
    result_ids: dict[str,Any]
    warnings: list[str]
    error: Error | None
    operation: str
    submitted_at: Any
    started_at: Any
    finished_at: Any
    summary: dict[str,Any]
