import json
import runpy
from pathlib import Path
import pytest
from signal_service.api.models import Strategy
from signal_service.application.validate import validate_payload
from signal_service.domain.ast import Invalid, validate_strategy
from signal_service.domain.strategy import strategy_hash
from signal_service.domain.function_spec import SEMANTICS_VERSIONS, registry

ROOT=Path(__file__).resolve().parents[2]
MANIFEST=ROOT/'docs/function-mapping.json'
EXAMPLES=json.loads((ROOT/'examples/v04-uat-strategies.json').read_text())


def test_manifest_deterministic_and_registry_exact():
    script=runpy.run_path(str(ROOT/'scripts/build_function_manifest.py'))
    raw=MANIFEST.read_text(); data=json.loads(raw)
    assert script['render'](data)==raw
    assert len(data['allowlist'])==50
    for version in SEMANTICS_VERSIONS:
        assert set(data['engine_registry'][version])==set(registry(version))
    for row in data['allowlist']:
        assert bool(row['engine_functions'])==(row['disposition']=='implemented')
        assert all(n in registry('explorer-2') for n in row['engine_functions'])
        assert row['parity_status']!='verified'

@pytest.mark.parametrize('p',EXAMPLES['valid_payloads'],ids=lambda p:p['name'])
def test_valid_example_hash(p):
    normalized=Strategy.model_validate(p).model_dump(mode='json')
    validate_strategy(normalized)
    answer=validate_payload(normalized)
    assert answer==dict(valid=True,semantics_version='explorer-2',strategy_hash=strategy_hash(normalized),warnings=[])
    from uuid import uuid4
    assert validate_payload({**normalized,'strategy_id':str(uuid4())})==answer

@pytest.mark.parametrize('case',EXAMPLES['rejected_payloads'],ids=lambda c:c['name'])
def test_rejected_examples(case):
    p=Strategy.model_validate(case['payload']).model_dump(mode='json')
    with pytest.raises(Invalid) as original: validate_strategy(p)
    with pytest.raises(Invalid) as preview: validate_payload(p)
    assert preview.value.path==original.value.path

@pytest.mark.parametrize('entry',[{'call':'gt','args':[{'field':'close'}]}, {'call':'gt','args':[{'literal':True},{'literal':0}]}, {'call':'gt','args':[{'call':'sma','args':[{'field':'close'},{'literal':2001}]},{'literal':0}]}, {'call':'gt','args':[{'literal':float('nan')},{'literal':0}]}])
def test_invalid_shapes(entry):
    p=Strategy(name='invalid',semantics_version='explorer-2',entry=entry).model_dump(mode='json')
    with pytest.raises(Invalid): validate_payload(p)

def test_node_and_depth_caps():
    node={'literal':True}
    for _ in range(24):node={'call':'not','args':[node]}
    p=Strategy(name='depth',semantics_version='explorer-2',entry=node).model_dump(mode='json')
    with pytest.raises(Invalid,match='256 nodes or depth 24'):validate_payload(p)
    node={'literal':True}
    for _ in range(8):node={'call':'and','args':[node,node]}
    p=Strategy(name='nodes',semantics_version='explorer-2',entry=node).model_dump(mode='json')
    with pytest.raises(Invalid,match='256 nodes or depth 24'):validate_payload(p)


def test_v03_explorer2_example_hashes_unchanged():
    examples=json.loads((ROOT/'examples/v03-strategies.json').read_text())['valid_payloads']
    assert [strategy_hash(p) for p in examples]==[
        'c315e588c6bc755fb3d6bb45f39ff2ab42a54606fe9f919c14b6cadb4dc50708',
        'e4d7cd79d0c9b6f4612e108a989052726cd9a1e4d66aa30c06c8f232a986f662',
        '299764c599ee7ee0e20de4541eea2ea45a227d3d02d5eca415233de566fc85f2',
        'd69f53630392ab58cd18ca0e57ad934493e4161a1523a6f228655a9b93dd5001',
        '4718764c0c603b9ab4bd043a9261fc6b2f063f0615436adaf8f2ae374aaa1e07',
    ]
