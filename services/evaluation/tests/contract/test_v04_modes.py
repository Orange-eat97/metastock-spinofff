"""Legacy canonical requests and new optional field validation."""
import hashlib,json
import pytest
from pydantic import ValidationError
from evaluation.api.models import ForwardPayload, BacktestPayload

OLD=dict(signal_run_id='10000000-0000-0000-0000-000000000001',metric_set_version='metrics-1',start_date='2025-01-02',end_date='2025-01-06',horizons=[1,5,10,20],baseline=False)

def digest(p):
    return hashlib.sha256(json.dumps(p,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def test_legacy_canonical_payload_and_strict_hash():
    implicit={k:v for k,v in OLD.items() if k not in ('horizons','baseline')}
    for p in (OLD,implicit,OLD|{'research_mode':'strict'}):
        obj=ForwardPayload.model_validate(p)
        assert obj.research_mode=='strict' and obj.canonical_payload()==OLD
        assert digest(obj.canonical_payload())==digest(OLD)
    opt=ForwardPayload.model_validate(OLD|{'research_mode':'price_series'})
    assert opt.canonical_payload()==OLD|{'research_mode':'price_series'} and digest(opt.canonical_payload())!=digest(OLD)


@pytest.mark.parametrize('mode',[None,'relaxed','PRICE_SERIES',True,1,{}])
def test_invalid_mode_rejected(mode):
    with pytest.raises(ValidationError): ForwardPayload.model_validate(OLD|{'research_mode':mode})


def test_backtest_payload_rejects_user_policy_override():
    with pytest.raises(ValidationError): BacktestPayload.model_validate(dict(backtest_run_id=OLD['signal_run_id'],metric_set_version='metrics-1',research_mode='price_series'))
