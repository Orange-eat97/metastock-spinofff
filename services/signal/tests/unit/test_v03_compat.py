import numpy as np
from signal_service.domain.ast import digest, validate_strategy, Invalid
from signal_service.domain.strategy import strategy_hash
from signal_service.domain.function_spec import SPECS, registry
from signal_service.adapters.expression_numpy import Evaluator
from test_expressions import call, field, lit, Reference
import pytest

FROZEN = dict(name="frozen v1", semantics_version="explorer-1", entry=call("gt",field(),call("sma",field(),lit(2))),exit=None,outputs={"mean":call("sma",field(),lit(2))})

def test_frozen_v1():
    assert digest(SPECS)=="1f040d7cc9e3697316d14987504fa7fe3a9c2b65aecc13341f80f5c51f74f11c"
    assert strategy_hash(FROZEN)=="b8a39d547a143766421271cde00dd21f0be0943385fa1d886ddf51d92f1dfe8a"
    assert validate_strategy(FROZEN)=={"mean":"N"}
    e=Evaluator({"close":np.array([1.,2.,3.,np.nan,5.,4.])},Reference())
    np.testing.assert_equal(e.evaluate(FROZEN["entry"],"entry").values,[np.nan,1,1,np.nan,np.nan,0])
    np.testing.assert_equal(e.evaluate(FROZEN["outputs"]["mean"],"mean").values,[np.nan,1.5,2.5,np.nan,np.nan,4.5])
    assert set(registry("explorer-1")) < set(registry("explorer-2"))

def test_version_gate():
    s={**FROZEN,"outputs":{"new":call("maximum",field(),lit(1))}}
    with pytest.raises(Invalid): validate_strategy(s)
    assert validate_strategy({**s,"semantics_version":"explorer-2"})=={"new":"N"}
    with pytest.raises(Invalid): validate_strategy({**s,"semantics_version":"explorer-3"})
