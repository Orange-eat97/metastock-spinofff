import json
from pathlib import Path
import pytest
from signal_service.domain.ast import validate_strategy, Invalid

ROOT=Path(__file__).resolve().parents[2]

def test_mapping_and_examples():
    mapping=json.loads((ROOT/'docs/function-mapping.json').read_text())['allowlist']
    assert len(mapping)==len({row['name'].lower() for row in mapping})==50
    assert sum(row['disposition']=='implemented' for row in mapping)==35
    assert sum(row['disposition']=='deferred' for row in mapping)==13
    assert sum(row['disposition']=='optional_not_implemented' for row in mapping)==2
    examples=json.loads((ROOT/'examples/v03-strategies.json').read_text())
    assert len(examples['valid_payloads'])>=5
    for strategy in examples['valid_payloads']: validate_strategy(strategy)
    with pytest.raises(Invalid): validate_strategy(examples['rejected_payload'])
