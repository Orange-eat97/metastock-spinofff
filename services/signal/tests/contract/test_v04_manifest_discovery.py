"""Discovery and static manifest must agree; does not invoke DB or the worker."""
import json
from pathlib import Path
from fastapi.testclient import TestClient
from signal_service.api.routes import app

ROOT=Path(__file__).resolve().parents[2]


def test_manifest_matches_discovery():
    static=json.loads((ROOT/'docs/function-mapping.json').read_text())['engine_registry']
    client=TestClient(app)
    for version in ('explorer-1','explorer-2'):
        response=client.get('/v1/functions',params={'semantics_version':version,'limit':100})
        assert response.status_code==200,response.text
        data=response.json(); assert data['next_cursor'] is None
        assert set(x['name'] for x in data['items'])==set(static[version])
        for spec in data['items']:
            spec.pop('backend_version') # runtime library version is not a static registry field
            expected=static[version][spec['name']]
            assert spec=={k:v for k,v in expected.items() if k not in ('argument_names','available_in')}
    assert client.get('/v1/functions').json()==client.get('/v1/functions',params={'semantics_version':'explorer-1'}).json()
