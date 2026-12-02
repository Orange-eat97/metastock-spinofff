# Proposed S2 validation endpoint — lead freeze required

The P0 patch supplies `application.validate.validate_payload`, a pure operation
on the existing normalized Strategy payload. It does not expose a new HTTP
route before the integration lead freezes the proposed API amendment.

Proposed `POST /v1/strategies/validate`: existing `Strategy` model as direct
body, not a job envelope; HTTP 200 `{valid:true, semantics_version:"explorer-2",
strategy_hash:"<sha256>", warnings:[]}`. Explorer 1 is also accepted. Invoke
`validate_payload(payload.model_dump(mode="json"))`; use the existing `Invalid`
and Pydantic request exception handlers (422) and 64 KiB POST body limit (413).
The operation has no `repository` dependency and does not allocate IDs, write
jobs/strategies, query the database, execute indicators or call an LLM.

Hash is exactly `domain.strategy.strategy_hash`: sorted canonical JSON of name,
entry, exit, outputs, semantics_version. `strategy_id` and transport fields are
excluded. Registration of the same normalized valid payload uses the same hash.
Preview validates schema/AST, not existence of an optional strategy ID, data
availability or profitability; the existing registration remains authoritative.

After freeze, mount this route, with the approved response model, on the existing
FastAPI app. Test that repository is never invoked, direct body is required,
accepted/rejected ASTs agree with registration, both versions work, malformed
and oversized bodies return structured errors, and no job/version rows change.
The existing registration computes the payload digest before domain validation;
review malformed non-finite JSON handling when wiring the route so that it cannot
surface an inconsistent 500 instead of a bounded validation error. Do not change
valid request hashes or idempotency behavior. No capability advertisement or
coordinator dependency on this proposed endpoint until the contract is frozen.
