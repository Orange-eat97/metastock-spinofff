from uuid import uuid4
from fastapi.testclient import TestClient
from signal_service.api.routes import app,repository
from signal_service.domain.function_spec import registry
from test_http import Fake


def test_discovery_version_selection():
    client=TestClient(app)
    def collect(params):
        result=[]; cursor=None
        while True:
            q={**params,'limit':7}
            if cursor: q['cursor']=cursor
            r=client.get('/v1/functions',params=q)
            assert r.status_code==200,r.text
            body=r.json(); result.extend(body['items']); cursor=body['next_cursor']
            if cursor is None: return result
    v1=collect({}); assert v1==collect({'semantics_version':'explorer-1'})
    v2=collect({'semantics_version':'explorer-2'})
    assert [x['name'] for x in v1]==sorted(registry('explorer-1'))
    assert [x['name'] for x in v2]==sorted(registry('explorer-2'))
    assert all(x['semantics_version']=='explorer-2' and 'unit' in x and 'initialization' in x for x in v2)
    adx=next(x for x in v2 if x['name']=='adx')
    assert adx['parameters'][0]['minimum']==2
    assert client.get('/v1/functions',params={'semantics_version':'explorer-3'}).status_code==422
    assert client.get('/v1/functions',params={'cursor':'adx'}).status_code==422
    assert client.get('/v1/capabilities').json()['semantics_versions']==['explorer-1','explorer-2']


def test_register_versions():
    app.dependency_overrides[repository]=lambda:Fake()
    try:
        client=TestClient(app)
        for version,status in [('explorer-1',422),('explorer-2',202),('explorer-3',422)]:
            body=dict(request_id=str(uuid4()),idempotency_key=str(uuid4()),payload=dict(name='event',semantics_version=version,entry={'call':'recent_event','args':[{'literal':True},{'literal':2}]}))
            assert client.post('/v1/strategies',json=body).status_code==status
    finally:
        app.dependency_overrides.clear()
