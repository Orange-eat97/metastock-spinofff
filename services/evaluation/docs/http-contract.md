# Evaluation HTTP v1

FastAPI `/openapi.json` is generated from `src/evaluation/api/models.py` and routes; `/docs` is local Swagger UI. Every POST uses envelope `request_id` UUID, `idempotency_key` nonempty string <=256, `payload` object, no unknown fields. Active jobs return 202, terminal replays 200. New job validates published input/compatibility, persists pending before return. Error object `{code,message,details}`. POST bodies <=64 KiB. All commands use metrics-1 only.

| Method / path | Payload |
|---|---|
| POST /v1/screening-evaluations | screening_run_id UUID, metric_set_version |
| POST /v1/backtest-evaluations | backtest_run_id UUID, metric_set_version |
| POST /v1/forward-evaluations | signal_run_id UUID, metric_set_version, start_date/end_date ISO, horizons 1–10 distinct ints 1..252 (default 1,5,10,20), baseline false; optional `research_mode` (`strict` default or `price_series`) |
| POST /v1/comparisons | evaluation_run_ids 2–5 distinct UUIDs, policy `{changed_dimension?: string}` |
| GET /v1/runs/{run_id} | Status, result IDs, warnings/error, timestamps, bounded summary |
| GET /v1/runs/by-key | operation, idempotency_key |
| GET /health/live | Process health |
| GET /health/ready | Own DB/schema/runtime role readiness |
| GET /v1/version | Implementation, build ID, dependency digest |
| GET /v1/capabilities | Contract versions, packs, options and limits |

Example request (replace UUIDs with actual published IDs):

```json
{
  "request_id": "f7b18b38-1048-45fa-9ec7-5b5abcaaf780",
  "idempotency_key": "research-123-forward-1",
  "payload": {
    "signal_run_id": "10000000-0000-0000-0000-000000000001",
    "metric_set_version": "metrics-1",
    "start_date": "2025-01-02",
    "end_date": "2025-01-06",
    "horizons": [1, 2],
    "baseline": false
  }
}
```

```json
{"run_id":"cb4a7771-8190-4852-9479-af1658ca8e18","status":"pending","result_ids":{},"warnings":[],"error":null}
```

After terminal success, result_ids contains evaluation_run_id or comparison_id; ID equals job run_id. Client polls GET and can recover uncertain submission with by-key or exact replay. Same operation/key with different normalized payload => 409. Failed jobs remain failed on replay; new key for intentional reattempt. Missing input 404, invalid request/unsupported option 422, conflicting revision or comparison 409, temporary DB outage 503, unexpected failure 500. Worker errors persisted on run. No bulk price/signal/equity/event arrays returned; detailed metrics via SQL. Comparisons preserve sample counts and warnings, never ranking. Changed dimension accepted only if exactly one of the explicitly supported compatibility fields differs; strategy version itself may differ. Pack/metric version cannot change. Full compatibility/config inputs are stored in runs; comparison summary hashes potentially large changed values.

## v0.4 research mode

`GET /v1/capabilities` advertises `research_modes: ["strict", "price_series"]` for Pack C. Omitted and explicit strict produce the original normalized payload (the new field is removed only for strict), including its original idempotency hash. Explicit `price_series` changes the canonical request; reusing a strict key for opt-in returns `409 IDEMPOTENCY_CONFLICT`. Backtest evaluation does not accept a research-mode field: it derives the mode from the published S3 execution config and semantics (`hypothetical-1` / `hypothetical-price-series-1`). Unknown or mismatched semantics are rejected. Cross-mode B/C comparisons are rejected even if another changed dimension is declared. Pack A is unaffected.

For an opt-in forward request, add `"research_mode": "price_series"` inside the payload shown above. Results are hypothetical supplied price-series returns, not investor total returns. No costs or corporate-action accounting are modeled in C. In B, the existing canonical S3 equity/trades are evaluated, not re-simulated. Full mode, basis/source and coverage lineage remains in the immutable JSON run config and metric provenance; existing event and metric SQL schemas are unchanged. See `v04-price-series.md` for examples and QA limitations.
