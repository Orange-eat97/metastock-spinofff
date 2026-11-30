from decimal import Decimal
import pytest
from pydantic import ValidationError
from backtest.domain.execution import Execution,canonical,digest,check_costs,Fault
from backtest.domain.events import money

def test_hash():
    assert digest(canonical(Execution(target_return="0.20")))==digest(canonical(Execution(target_return="0.2")))

def test_options():
    with pytest.raises(ValidationError):
        Execution(quantity=1.5)
    with pytest.raises(ValidationError):
        Execution(target_return="NaN")
    with pytest.raises(Fault):
        check_costs(Execution(slippage_bps=1))

def test_round_half_even():
    assert money(Decimal("1.0000000000005"))==Decimal("1.000000000000")
