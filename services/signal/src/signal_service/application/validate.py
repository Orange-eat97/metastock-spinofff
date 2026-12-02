"""Pure validation preparation for the proposed control-plane operation.

No database or job dependency. The HTTP endpoint remains subject to the lead's
contract freeze. Input is the same normalized Strategy payload as registration.
"""
from ..domain.ast import validate_strategy
from ..domain.strategy import strategy_hash


def validate_payload(payload):
    validate_strategy(payload)
    return {'valid': True, 'semantics_version': payload['semantics_version'],
            'strategy_hash': strategy_hash(payload), 'warnings': []}
