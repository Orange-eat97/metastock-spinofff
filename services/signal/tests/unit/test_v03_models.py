import pytest
from pydantic import ValidationError
from signal_service.api.models import Strategy

@pytest.mark.parametrize('version',['explorer-1','explorer-2'])
def test_strategy_version_model(version):
    s=Strategy(name='test',entry={'literal':True},semantics_version=version)
    assert s.model_dump(mode='json')['semantics_version']==version

def test_unknown_version():
    with pytest.raises(ValidationError): Strategy(name='test',entry={'literal':True},semantics_version='explorer-3')
