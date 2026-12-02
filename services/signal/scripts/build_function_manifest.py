"""Enrich the original 50-name mapping from the existing versioned registry.

Run from service root: PYTHONPATH=src python scripts/build_function_manifest.py
Use --check to reject stale generated fields. No RAG service or network access.
"""
import argparse
import json
from pathlib import Path
from signal_service.domain.function_spec import FIELDS, SEMANTICS_VERSIONS, registry, period_minimum

ROOT = Path(__file__).resolve().parents[1]
MAPPING = ROOT / 'docs/function-mapping.json'
BASELINE = '193b70fa27276ae2d0b72c2a9883bdf13021bb79'
EVIDENCE = f'https://github.com/Orange-eat97/metastock-spinofff/blob/{BASELINE}/qa-artifacts/v0.3/unified-green/offline-s2.xml'
# Names and spelling taken from the original validator at 34928954, not aliases
# invented from the registry. A compound translation lists every required call.
TARGETS = {
    'RSI': ['rsi'], 'Mov': ['sma','ema','wma','trima'], 'Cross': ['cross_above','cross_below'],
    'Ref': ['lag'], 'HHV': ['rolling_max'], 'LLV': ['rolling_min'],
    'MACD': ['macd_line','macd_signal','macd_hist'], 'If': ['if_else'], 'Abs': ['abs'],
    'Sum': ['rolling_sum','count_true'], 'ROC': ['roc','sub','lag'], 'ATR': ['atr'],
    'Max': ['maximum'], 'Min': ['minimum'], 'Cum': ['cum'], 'ValueWhen': ['value_when'],
    'BarsSince': ['bars_since'], 'LastValue': [], 'ADX': ['adx'], 'Alert': ['recent_event'],
    'AroonDown': ['aroon_down'], 'AroonUp': ['aroon_up'], 'ATAN': ['atan2'],
    'BBandBot': ['bollinger_lower'], 'BBandTop': ['bollinger_upper'], 'Cos': ['cos'],
    'Divergence': [], 'Fml': [], 'FmlVar': [], 'Input': [], 'MDI': ['minus_di'],
    'PDI': ['plus_di'], 'Peak': [], 'PeakBars': [], 'RVI': [], 'Security': [], 'Sin': ['sin'],
    'Sqrt': ['sqrt'], 'Stdev': ['rolling_std'], 'Stoch': ['stoch_k','stoch_d'],
    'StochMomentum': [], 'Trough': [], 'TroughBars': [], 'Typical': ['typical'],
    'Var': ['variance'], 'Wilders': ['wilders'], 'WillR': ['willr'], 'WriteIf': [], 'WriteVal': [], 'Zig': [],
}
APPROXIMATIONS = {'ATAN','Cos','Sin','Stoch','MACD','Mov','BBandBot','BBandTop','RSI','Stdev','Var','Wilders','WillR','ADX','MDI','PDI','AroonDown','AroonUp','ATR'}


def argument_names(name, spec):
    if name.startswith('macd_'): return ['series','fast','slow','signal']
    if name.startswith('bollinger_'): return ['series','period','multiplier']
    if name in ('stoch_k','stoch_d'): return ['high','low','close','fast_k','slow_k','slow_d']
    if name in ('atr','adx','plus_di','minus_di','willr'): return ['high','low','close','period']
    if name in ('aroon_up','aroon_down'): return ['high','low','period']
    if name == 'typical': return ['high','low','close']
    if name == 'atan2': return ['y','x']
    if name == 'value_when': return ['occurrence','condition','value']
    if name in ('count_true','recent_event'): return ['condition','period']
    if name == 'bars_since': return ['condition']
    if name == 'lag': return ['series','lag']
    if name == 'if_else': return ['condition','when_true','when_false']
    if spec['arguments'] == ['N','I']: return ['series','period']
    return ['argument_'+str(i) for i in range(len(spec['arguments']))]


def descriptor(name, spec):
    names = argument_names(name,spec)
    assert len(names)==len(spec['arguments'])
    parameters = []
    for i, typ in enumerate(spec['arguments']):
        if typ in ('I','L','P'):
            parameters.append(dict(index=i,literal_only=True,minimum=0 if typ=='P' else period_minimum(name,i,typ,spec),exclusive_minimum=typ=='P',maximum=2000,integer=typ!='P'))
    return {**spec, 'argument_names': names, 'parameters': parameters,
            'constraints': ['fast < slow'] if name.startswith('macd_') else [],
            'available_in': [v for v in SEMANTICS_VERSIONS if name in registry(v)]}


def enrich(data):
    assert [x['name'] for x in data['allowlist']]==list(TARGETS), 'original inventory drift'
    specs=registry('explorer-2')
    for row in data['allowlist']:
        name=row['name']; targets=TARGETS[name]
        assert bool(targets)==(row['disposition']=='implemented')
        assert all(n in specs for n in targets)
        row['engine_functions']=targets
        row['mapping_kind']=('approximation_or_convention_unverified' if name in APPROXIMATIONS else 'documented_subset') if targets else 'unsupported'
        if targets:
            evidence=[('test_wrapper_parity' if specs[n]['backend']=='talib' else 'test_numpy_registry_dispatch')+f'[{n}]' for n in targets]
            row['qa_status']='v03_integrated_engine_tests_passed'
            row['engine_test_evidence']={'source':EVIDENCE,'baseline':BASELINE,'test_nodes':evidence,'scope':'engine behavior, not MetaStock equivalence'}
        else:
            row['engine_test_evidence']=None
    data['manifest_version']='s2-function-mapping-1'
    data['qa_evidence']={'source':EVIDENCE,'junit_blob_sha':'ce563ea9b941d4f292bd839bd20396a0f4d1460f','passed':106,'failed':0,'errors':0,'skipped':0,'talib_wrapper':'0.6.8','scope':'historical integrated v0.3 run; not a new v0.4 run or MetaStock parity'}
    data['ast_contract']={'node_shapes':[{'field':'one allowed field'},{'literal':'finite number or Boolean'},{'call':'canonical engine name','args':'ordered AST list'}], 'fields':list(FIELDS),'types':{'N':'numeric expression','B':'Boolean expression','T':'same generic numeric or Boolean type','I':'bounded positive integer literal','L':'bounded nonnegative integer literal','P':'bounded positive numeric literal'}, 'limits':{'nodes':256,'depth':24,'outputs':64,'period':2000,'request_bytes':65536}, 'entry':'B','exit':'B or null','aliases_executable':False, 'default_discovery_version':'explorer-1'}
    data['engine_registry']={v:{n:descriptor(n,s) for n,s in sorted(registry(v).items())} for v in SEMANTICS_VERSIONS}
    return data


def render(data):
    return json.dumps(enrich(data),ensure_ascii=False,indent=2)+'\n'

if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--check',action='store_true'); args=parser.parse_args()
    original=MAPPING.read_text(encoding='utf-8'); generated=render(json.loads(original))
    if args.check:
        if original!=generated: raise SystemExit('function mapping is stale; regenerate')
    else: MAPPING.write_text(generated,encoding='utf-8')
