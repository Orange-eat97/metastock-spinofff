from uuid import uuid4
import pytest
from pydantic import ValidationError
from evaluation.api.models import Command, ForwardPayload, ComparisonPayload
from evaluation.domain.comparison import validate_comparison
from evaluation.domain.errors import ServiceError


def payload(**kw):
    return dict(signal_run_id=str(uuid4()),metric_set_version='metrics-1',start_date='2025-01-02',end_date='2025-01-03')|kw

@pytest.mark.parametrize('kw',[{'horizons':[1,1]}, {'horizons':[0]}, {'horizons':[253]}, {'horizons':[True]}, {'horizons':['1']}, {'baseline':True}, {'metric_set_version':'1.0'}, {'start_date':'2025-01-04'}, {'extra':1}])
def test_invalid_forward(kw):
    with pytest.raises(ValidationError): ForwardPayload.model_validate(payload(**kw))

def test_valid_command():
    obj=Command[ForwardPayload].model_validate(dict(request_id=str(uuid4()),idempotency_key='k',payload=payload()))
    assert obj.payload.horizons==[1,5,10,20]
    assert obj.payload.model_dump(mode='json')['start_date']=='2025-01-02'

def test_comparison():
    def run(revision=1,universe=[1]):
        return {'pack':'C','metric_set_version':'metrics-1','config':{'compatibility':{'market_revision':revision,'universe':universe}}}
    assert validate_comparison([run(),run()])==[]
    with pytest.raises(ServiceError) as e: validate_comparison([run(),run(2)])
    assert e.value.http_status==409
    assert validate_comparison([run(),run(2)],'market_revision')==['market_revision']
    with pytest.raises(ServiceError): validate_comparison([run(),run(2,[2])],'market_revision')
    with pytest.raises(ValidationError): ComparisonPayload(evaluation_run_ids=[uuid4()])
