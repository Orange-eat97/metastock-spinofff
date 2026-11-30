from uuid import uuid4
from datetime import datetime,timezone
from fastapi.testclient import TestClient
from signal_service.api.routes import app,repository
from signal_service.domain.ast import validate_strategy

class Fake:
    def submit(self,op,request_id,key,p):
        if op=="strategies": validate_strategy(p)
        assert len(key)>0
        if op=="signals": assert p["instrument_ids"]==[1,2]
        return dict(run_id=uuid4(),status="pending",result_ids={},warnings=[],error=None,operation=op,
                    submitted_at=datetime.now(timezone.utc),started_at=None,finished_at=None,summary={}),True

def test_http():
    app.dependency_overrides[repository]=lambda:Fake()
    try:
        client=TestClient(app) # no lifespan; no database worker in contract test
        assert client.get("/health/live").status_code==200
        assert client.get("/v1/functions?limit=2").json()["next_cursor"]
        assert client.get("/openapi.json").status_code==200
        p=dict(strategy_version_id=str(uuid4()),market_revision=1,instrument_ids=[2,1,2],start_date="2025-01-02",end_date="2025-01-03")
        cmd=dict(request_id=str(uuid4()),idempotency_key="one",payload=p)
        assert client.post("/v1/signals",json=cmd).status_code==202
        cmd["payload"]["unexpected"]=1
        assert client.post("/v1/signals",json=cmd).status_code==422
        bad=dict(request_id=str(uuid4()),idempotency_key="bad",payload=dict(name="bad",entry={"call":"exec","args":[]},semantics_version="explorer-1"))
        response=client.post("/v1/strategies",json=bad)
        assert response.status_code==422 and response.json()["details"]["path"]=="entry"
        assert client.post("/v1/strategies",content=b"x"*65537).status_code==413
    finally:
        app.dependency_overrides.clear()
