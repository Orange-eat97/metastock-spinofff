from datetime import date
from typing import Annotated,Literal,Generic,TypeVar
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,StrictBool,StrictInt,StrictStr,field_validator,model_validator
from ..domain.comparison import DIMENSIONS

class StrictModel(BaseModel):
    model_config=ConfigDict(extra='forbid')

class ScreeningPayload(StrictModel):
    screening_run_id:UUID
    metric_set_version:Literal['metrics-1']

class BacktestPayload(StrictModel):
    backtest_run_id:UUID
    metric_set_version:Literal['metrics-1']

Horizon=Annotated[StrictInt,Field(ge=1,le=252)]
class ForwardPayload(StrictModel):
    signal_run_id:UUID
    metric_set_version:Literal['metrics-1']
    start_date:date
    end_date:date
    horizons:list[Horizon]=Field(default_factory=lambda:[1,5,10,20],min_length=1,max_length=10)
    baseline:StrictBool=False
    research_mode:Literal['strict','price_series']='strict'

    def canonical_payload(self):
        payload=self.model_dump(mode='json')
        # Preserve v0.3 canonical JSON exactly, including legacy idempotency keys.
        if self.research_mode=='strict': payload.pop('research_mode')
        return payload

    @field_validator('start_date','end_date',mode='before')
    @classmethod
    def date_only(cls,v):
        if not isinstance(v,str) or len(v)!=10: raise ValueError('ISO YYYY-MM-DD required')
        return v

    @model_validator(mode='after')
    def check(self):
        if self.start_date>self.end_date or len(set(self.horizons))!=len(self.horizons): raise ValueError('ordered dates and distinct horizons required')
        if self.baseline: raise ValueError('baseline is not supported in metrics-1 prototype')
        return self

class Policy(StrictModel):
    changed_dimension:StrictStr|None=None
    @field_validator('changed_dimension')
    @classmethod
    def dimension(cls,v):
        if v is not None and v not in DIMENSIONS: raise ValueError('unsupported comparison dimension')
        return v

class ComparisonPayload(StrictModel):
    evaluation_run_ids:list[UUID]=Field(min_length=2,max_length=5)
    policy:Policy=Field(default_factory=Policy)
    @field_validator('evaluation_run_ids')
    @classmethod
    def unique(cls,v):
        if len(set(v))!=len(v): raise ValueError('distinct evaluation IDs required')
        return v

P=TypeVar('P')
class Command(StrictModel,Generic[P]):
    request_id:UUID
    idempotency_key:Annotated[StrictStr,Field(min_length=1,max_length=256)]
    payload:P

class Error(StrictModel):
    code:str
    message:str
    details:dict

class RunResponse(StrictModel):
    run_id:UUID
    status:Literal['pending','running','succeeded','failed']
    result_ids:dict[str,str]
    warnings:list[str]
    error:Error|None
