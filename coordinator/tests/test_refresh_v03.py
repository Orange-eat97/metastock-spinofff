"""Deterministic v0.3 control-plane tests; no provider or database access."""
import copy
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from coordinator.adapters import HTTP, Postgres
from coordinator.engine import Engine, Failed, Pending, validate
from test_engine import Memory, config


class Store(Memory):
    def __init__(self, c):
        super().__init__(c)
        self.history = []
        self.head_calls = 0
        self.resolutions = []
        self.sessions = []
        self.versions = {v: 'explorer-' + str(i + 1)
                         for i, v in enumerate(c.get('strategy_version_ids', []))}

    def save(self, eid, manifest):
        super().save(eid, manifest)
        self.history.append(copy.deepcopy(manifest))

    def head(self):
        self.head_calls += 1
        return self.rev

    def resolve_tickers(self, revision, tickers):
        self.resolutions.append((revision, tickers))
        return [101, 102]

    def session(self, revision, ids, as_of):
        self.sessions.append((revision, list(ids), as_of))

    def strategy(self, version):
        return {'strategy_version_id': version, 'strategy_hash': 'immutable',
                'semantics_version': self.versions.get(version, 'explorer-1')}


class Services:
    """Durable job double with response-loss injection after acceptance."""
    keys = {'ingestions': 'ingest_run_id', 'publications': 'market_revision',
            'strategies': 'strategy_version_id', 'signals': 'signal_run_id',
            'screenings': 'screening_run_id', 'screening-evaluations': 'evaluation_run_id',
            'backtests': 'backtest_run_id', 'backtest-evaluations': 'evaluation_run_id',
            'forward-evaluations': 'evaluation_run_id'}

    def __init__(self, revision=8):
        self.revision = revision
        self.jobs = {}
        self.posts = []
        self.lookups = []
        self.lose = None
        self.failure = None
        self.refresh_supported = True
        self.providers = ['fixture', 'yahoo']
        self.semantics = ['explorer-1', 'explorer-2']
        self.before_post = None

    def metadata(self, service):
        caps = ({'refresh': self.refresh_supported, 'providers': self.providers}
                if service == 'market' else {'semantics_versions': self.semantics}
                if service == 'signal' else {})
        return copy.deepcopy({'version': {'build': 'test', 'dependency_digest': 'test'},
                              'capabilities': caps})

    def lookup(self, service, operation, key):
        self.lookups.append((service, operation, key))
        return copy.deepcopy(self.jobs.get(key))

    def submit(self, service, operation, envelope):
        key = envelope['idempotency_key']
        assert key not in self.jobs, 'duplicate remote POST'
        if self.before_post:
            self.before_post(operation, envelope)
        self.posts.append((service, operation, copy.deepcopy(envelope)))
        result = self.revision if operation == 'publications' else str(uuid4())
        error = None
        if self.failure and self.failure[0] in key:
            error = {'code': self.failure[1], 'message': 'synthetic failure'}
        r = {'run_id': str(uuid4()), 'status': 'failed' if error else 'succeeded',
             'result_ids': {} if error else {self.keys[operation]: result},
             'error': error, 'warnings': [], 'summary': {}}
        if operation == 'ingestions':
            r['warnings'] = ['ACTION_COVERAGE_UNKNOWN']
            r['summary'] = {'refresh_plan_id': str(uuid4()), 'requested_ranges': 2}
        self.jobs[key] = r
        if self.lose == operation:
            self.lose = None
            raise Pending('LOST_RESPONSE')
        return copy.deepcopy(r)

    def poll(self, service, rid):
        return copy.deepcopy(next(r for r in self.jobs.values() if r['run_id'] == rid))

    def wait(self, seconds):
        pass

    def operations(self, op):
        return [env for _, name, env in self.posts if name == op]


def refresh_batch():
    c = config()
    c.pop('instrument_ids')
    c['tickers'] = ['MSFT', 'AAPL', 'MSFT']
    c['refresh'] = {'provider': 'yahoo', 'tickers': ['MSFT', 'AAPL'], 'mode': 'refresh'}
    return c


def test_refresh_defaults_only_mode_and_preserves_explicit_legacy_modes():
    raw = {'mode': 'refresh', 'refresh': {'provider': 'fixture', 'tickers': ['B', 'A', 'B']}}
    result = validate(raw)
    assert result['refresh'] == {'provider': 'fixture', 'tickers': ['A', 'B'], 'mode': 'refresh'}
    assert 'mode' not in raw['refresh']
    for mode in ('backfill', 'repair'):
        raw['refresh'].update(mode=mode, start_date='2024-07-01', end_date='2024-07-03')
        assert validate(raw)['refresh']['mode'] == mode


@pytest.mark.parametrize('payload', [None, [], {}, {'provider': 'fixture'},
    {'provider': 4, 'tickers': ['GOLD']}, {'provider': ' ', 'tickers': ['GOLD']},
    {'provider': 'fixture', 'tickers': 'GOLD'}, {'provider': 'fixture', 'tickers': []},
    {'provider': 'fixture', 'tickers': [1]}, {'provider': 'fixture', 'tickers': [' ']},
    {'provider': 'fixture', 'tickers': ['GOLD'], 'mode': 'latest'},
    {'provider': 'fixture', 'tickers': ['GOLD'], 'start_date': 1},
    {'provider': 'fixture', 'tickers': ['GOLD'], 'end_date': '2024-02-30'},
    {'provider': 'fixture', 'tickers': ['GOLD'], 'start_date': '2024-07-03', 'end_date': '2024-07-01'},
    {'provider': 'fixture', 'tickers': ['GOLD'], 'mode': 'repair'},
    {'provider': 'fixture', 'tickers': ['GOLD'], 'price_basis': 'raw_verified'}])
def test_invalid_refresh_payload(payload):
    c = refresh_batch()
    c['refresh'] = payload
    with pytest.raises(ValueError):
        validate(c)


@pytest.mark.parametrize('updates', [{'market_revision': 7}, {'import_config': {}},
                                      {'import_config': None}])
def test_incompatible_refresh_config(updates):
    with pytest.raises(ValueError):
        validate(dict(refresh_batch(), **updates))


def test_offline_fixture_unchanged_without_refresh_capability():
    c = json.loads((Path(__file__).parents[1] / 'examples/golden-import.json').read_text())
    assert validate(c) == c
    s, f = Store(c), Services()
    f.refresh_supported = False
    assert Engine(s, f).run(s.id)['state'] == 'complete'
    assert f.operations('ingestions')[0]['payload'] == c['import_config']
    assert len(f.posts) == 2


@pytest.mark.parametrize('revision', [7, 8])
def test_one_refresh_one_publish_shared_pinned_revision_and_warnings(revision):
    s, f = Store(refresh_batch()), Services(revision)
    def verify_durable(operation, envelope):
        stored = s.load(s.id)
        assert any(step.get('envelope') == envelope and step['state'] == 'submitted'
                   for step in stored['steps'].values())
        assert stored['resolved']['expected_parent_revision'] == 7
        if operation == 'signals':
            assert stored['resolved']['market_revision'] == revision
            assert stored['resolved']['instrument_ids'] == [101, 102]
    f.before_post = verify_durable
    m = Engine(s, f).run(s.id)
    assert m['state'] == 'complete'
    assert s.head_calls == 1
    assert len(f.posts) == 8
    assert len(f.operations('ingestions')) == len(f.operations('publications')) == 1
    assert f.operations('publications')[0]['payload']['expected_parent_revision'] == 7
    assert f.operations('publications')[0]['payload']['allow_partial'] is False
    assert m['resolved']['market_revision'] == revision
    assert m['resolved']['publication_unchanged'] == (revision == 7)
    assert s.resolutions == [(revision, ['AAPL', 'MSFT'])]
    assert s.sessions == [(revision, [101, 102], '2026-11-27')]
    signals = [e['payload'] for e in f.operations('signals')]
    assert [p['market_revision'] for p in signals] == [revision, revision]
    assert all(p['instrument_ids'] == [101, 102] and p['start_date'] == p['end_date'] == '2026-11-27' for p in signals)
    assert len({p['strategy_version_id'] for p in signals}) == 2
    assert [p['as_of'] for p in (e['payload'] for e in f.operations('screenings'))] == ['2026-11-27'] * 2
    assert len({e['payload']['signal_run_id'] for e in f.operations('screenings')}) == 2
    assert m['steps']['ingest']['warnings'] == ['ACTION_COVERAGE_UNKNOWN']
    assert m['steps']['ingest']['summary']['requested_ranges'] == 2
    assert set(v['semantics_version'] for v in m['resolved']['strategies'].values()) == {'explorer-1', 'explorer-2'}
    # The before_post callback above checks the durable snapshot synchronously.
    s.rev = 9
    assert Engine(s, f).run(s.id) == m
    assert len(f.posts) == 8


@pytest.mark.parametrize('op', ['ingestions', 'publications', 'screenings'])
def test_lost_response_keeps_attempt_key_and_recovers(op):
    s, f = Store(refresh_batch()), Services()
    f.lose = op
    with pytest.raises(Pending, match='LOST_RESPONSE'):
        Engine(s, f).run(s.id)
    key = f.operations(op)[0]['idempotency_key']
    interrupted = s.load(s.id)
    assert interrupted['state'] == 'running'
    # If publication already succeeded, another publication may advance head.
    if op != 'ingestions':
        s.rev = 9
    m = Engine(s, f).run(s.id)
    assert m['state'] == 'complete' and m['resolved']['market_revision'] == 8
    assert m['resolved']['expected_parent_revision'] == 7
    assert len(f.posts) == len(f.jobs) == 8
    assert sum(k == key for _, _, k in f.lookups) == 2
    assert all(step['attempt'] == 1 for step in m['steps'].values())


def test_register_lost_response_and_explorer2_passthrough():
    ast = {'name': 'new', 'semantics_version': 'explorer-2', 'entry': {'call': 'new_function', 'args': []}}
    s, f = Store({'mode': 'register', 'strategy': ast}), Services()
    f.lose = 'strategies'
    with pytest.raises(Pending):
        Engine(s, f).run(s.id)
    # A capability change must not prevent recovery of a previously accepted job.
    f.semantics = ['explorer-1']
    m = Engine(s, f).run(s.id)
    assert m['state'] == 'complete'
    assert len(f.posts) == 1 and f.posts[0][2]['payload'] == ast


@pytest.mark.parametrize('enabled,providers,code', [
    (False, ['yahoo'], 'REFRESH_UNAVAILABLE'), (True, ['fixture'], 'UNSUPPORTED_PROVIDER')])
def test_unsupported_refresh_or_provider_no_submission(enabled, providers, code):
    s, f = Store(refresh_batch()), Services()
    f.refresh_supported, f.providers = enabled, providers
    m = Engine(s, f).run(s.id)
    assert m['state'] == 'failed' and m['error'] == code
    assert not f.posts
    assert m['steps']['ingest']['error']['code'] == code
    assert Engine(s, f, True).run(s.id)['steps']['ingest']['attempt'] == 1
    assert not f.posts


def test_stale_parent_requires_new_experiment_not_hidden_repin():
    s, f = Store(refresh_batch()), Services()
    f.failure = ('/publish/', 'STALE_PARENT')
    m = Engine(s, f).run(s.id)
    assert m['state'] == 'failed' and m['error'] == 'STALE_PARENT'
    assert m['steps']['publish']['error']['code'] == 'STALE_PARENT'
    assert 'market_revision' not in m['resolved']
    s.rev = 8
    assert Engine(s, f, True).run(s.id)['error'] == 'STALE_PARENT'
    assert len(f.posts) == 2 and s.head_calls == 1
    new = Store(dict(refresh_batch(), submission_id=str(uuid4())))
    new.rev = 8
    f.failure = None
    f.revision = 9
    m2 = Engine(new, f).run(new.id)
    assert m2['resolved']['expected_parent_revision'] == 8
    assert m2['resolved']['market_revision'] == 9
    assert s.m['resolved']['expected_parent_revision'] == 7


@pytest.mark.parametrize('failed_step,blocked', [('signals', ['screen', 'A']), ('screen', ['A'])])
def test_partial_branch_failure_retry_preserves_successes(failed_step, blocked):
    s, f = Store(refresh_batch()), Services()
    f.failure = (f'/explorer/0/{failed_step}/', 'WORKER_LOST')
    partial = Engine(s, f).run(s.id)
    assert partial['state'] == 'partial'
    for suffix in blocked:
        assert partial['steps'][f'explorer/0/{suffix}']['state'] == 'blocked'
        assert 'envelope' not in partial['steps'][f'explorer/0/{suffix}']
    successes = {k: copy.deepcopy(v) for k, v in partial['steps'].items() if v['state'] == 'succeeded'}
    count = len(f.posts)
    Engine(s, f).run(s.id)
    assert len(f.posts) == count
    f.failure = None
    s.rev = 9
    m = Engine(s, f, True).run(s.id)
    assert m['state'] == 'complete'
    assert m['resolved']['market_revision'] == 8
    assert len(f.operations('publications')) == len(f.operations('ingestions')) == 1
    assert m['steps'][f'explorer/0/{failed_step}']['attempt'] == 2
    assert all(m['steps'][k] == v for k, v in successes.items())
    assert all(x['state'] == 'succeeded' for x in m['steps'].values())


def test_version_capability_failure_isolated_and_nonretryable():
    s, f = Store(refresh_batch()), Services()
    f.semantics = ['explorer-1']
    m = Engine(s, f).run(s.id)
    assert m['state'] == 'partial'
    assert m['steps']['explorer/1/signals']['error']['code'] == 'UNSUPPORTED_SEMANTICS'
    assert m['steps']['explorer/1/screen']['state'] == 'blocked'
    assert len(f.operations('signals')) == 1
    count = len(f.posts)
    Engine(s, f, True).run(s.id)
    assert len(f.posts) == count


def test_old_experiment_resumes_on_r1_after_new_batch_r2():
    old_config = config()
    old = Store(old_config)
    old.versions = {v: 'explorer-1' for v in old_config['strategy_version_ids']}
    f = Services()
    f.lose = 'screenings'
    with pytest.raises(Pending):
        Engine(old, f).run(old.id)
    new = Store(refresh_batch())
    assert Engine(new, f).run(new.id)['resolved']['market_revision'] == 8
    old.rev = 8
    assert Engine(old, f).run(old.id)['resolved']['market_revision'] == 7
    old_signals = [p['payload'] for p in f.operations('signals') if p['idempotency_key'].startswith(old.id)]
    assert len(old_signals) == 2 and {p['market_revision'] for p in old_signals} == {7}


def test_real_http_adapter_uses_existing_envelope_and_by_key_contract():
    seen = []
    key = 'experiment/ingest/1'
    env = {'request_id': str(uuid4()), 'idempotency_key': key,
           'payload': {'provider': 'fixture', 'tickers': ['GOLD'], 'mode': 'refresh'}}
    rid = str(uuid4())
    def handle(request):
        seen.append(request)
        if request.url.path == '/v1/runs/by-key':
            assert request.url.params['operation'] == 'ingestions'
            assert request.url.params['idempotency_key'] == key
            return httpx.Response(404)
        assert request.method == 'POST' and request.url.path == '/v1/ingestions'
        assert json.loads(request.content) == env
        return httpx.Response(202, json={'run_id': rid, 'status': 'pending'})
    client = HTTP({'market': 'http://test.invalid'}, transport=httpx.MockTransport(handle))
    try:
        assert client.lookup('market', 'ingestions', key) is None
        assert client.submit('market', 'ingestions', env)['run_id'] == rid
        assert len(seen) == 2
    finally:
        client.http.close()


def test_published_strategy_adapter_accepts_both_versions_without_ast_access():
    class Reader:
        def __init__(self, version): self.version = version
        def one(self, sql, args, code):
            assert 'signal_read.strategy_versions_v1' in sql
            assert 'canonical_ast' not in sql
            return {'strategy_version_id': args[0], 'semantics_version': self.version}
    for version in ('explorer-1', 'explorer-2'):
        assert Postgres.strategy(Reader(version), str(uuid4()))['semantics_version'] == version
    with pytest.raises(Failed, match='UNSUPPORTED_SEMANTICS'):
        Postgres.strategy(Reader('explorer-3'), str(uuid4()))


@pytest.mark.parametrize('code', ['HTTP_422', 'PROVIDER_UNAVAILABLE', 'PROVIDER_SCHEMA',
                                 'ACTION_RECONCILIATION_REQUIRED', 'INVALID_RANGE'])
def test_permanent_ingestion_failure_no_retry(code):
    s, f = Store(refresh_batch()), Services()
    f.failure = ('/ingest/', code)
    assert Engine(s, f).run(s.id)['error'] == code
    assert Engine(s, f, True).run(s.id)['error'] == code
    assert len(f.posts) == 1 and s.m['steps']['ingest']['attempt'] == 1


def test_pending_then_poll_preserves_job_and_summary():
    class PendingServices(Services):
        def submit(self, service, operation, envelope):
            result = super().submit(service, operation, envelope)
            return {'status': 'pending', 'run_id': result['run_id'], 'result_ids': {}}
    s, f = Store(refresh_batch()), PendingServices()
    m = Engine(s, f).run(s.id)
    assert m['state'] == 'complete' and len(f.posts) == 8
    assert m['steps']['ingest']['warnings'] == ['ACTION_COVERAGE_UNKNOWN']
    assert all(x['attempt'] == 1 for x in m['steps'].values())


def test_single_research_all_packs_retains_one_signal_run():
    c = {'mode': 'research', 'market_revision': 7, 'instrument_ids': [101],
         'strategy': {'name': 'v1', 'semantics_version': 'explorer-1', 'entry': {'literal': True}},
         'start_date': '2024-07-01', 'end_date': '2024-07-03', 'as_of': '2024-07-03',
         'packs': ['A', 'B', 'C'], 'execution': {}, 'horizons': [1, 2]}
    s, f = Store(c), Services()
    m = Engine(s, f).run(s.id)
    assert m['state'] == 'complete' and len(f.operations('signals')) == 1
    sig = m['steps']['explorer/0/signals']['result_ids']['signal_run_id']
    assert all(f.operations(op)[0]['payload']['signal_run_id'] == sig
               for op in ('screenings', 'backtests', 'forward-evaluations'))
    assert not f.operations('ingestions') and not f.operations('publications')
    assert len(f.operations('screening-evaluations')) == len(f.operations('backtest-evaluations')) == 1
