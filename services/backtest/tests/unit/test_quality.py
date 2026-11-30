from datetime import date
from decimal import Decimal as D
import pytest
from backtest.domain.quality import validate
from backtest.domain.execution import Fault
d=date(2025,1,2)
inst=dict(currency="USD",instrument_type="equity",exchange="XNYS")
cov=dict(action_coverage="verified",action_coverage_start=d,action_coverage_end=d,price_basis="raw_verified",source="fixture",calendar_status="verified",warnings=[])
bar=dict(session_date=d,open=D(10),high=D(11),low=D(9),close=D(10),volume=10,price_basis="raw_verified",source="fixture")
def test_valid():
    assert validate(inst,cov,[],[d],[bar],d,d)==[]
@pytest.mark.parametrize("c,a,b,reason",[
    (dict(cov,action_coverage="unknown"),[],[bar],"ACTION_COVERAGE_UNKNOWN"),
    (cov,[{"action_type":"split"}],[bar],"CORPORATE_ACTION"),
    (dict(cov,price_basis="vendor_reported_unverified"),[],[bar],"UNSUPPORTED_PRICE_BASIS"),
    (cov,[],[],"MISSING_SESSION"),
    (cov,[],[dict(bar,volume=0)],"ZERO_VOLUME_UNSUPPORTED")])
def test_ineligible(c,a,b,reason):
    with pytest.raises(Fault) as e:
        validate(inst,c,a,[d],b,d,d)
    assert e.value.code==reason
