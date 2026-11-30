# Verification record

Target branch inspected: `evaluation-service` at `44e5186c03b02e5db5e832cafd45c7b189f693ad` (README only). GitHub integration returned HTTP 403 `Resource not accessible by integration` on both create-tree and create-file; no remote commit. Patch includes only new service files, preserving repository README. Locally tested Python 3.13.5, NumPy 2.3.5, pytest 9.0.2, Pydantic 2.13.5. No Docker/PostgreSQL executable, no psycopg installation and no GitHub DNS in this runtime. Therefore the real PostgreSQL suite and image build were not executed; dependency lock is a pinned candidate, not a verified clean resolution.

Commands (from service directory):

- `PYTHONPATH=src pytest -q`: 18 passed, 1 skipped (PostgreSQL integration module import, missing psycopg).
- `python -m compileall -q src tests`: success (syntax compilation only; not runtime validation).
- CPU-only `PYTHONPATH=src python tests/benchmarks/forward_kernel.py --symbols N` (Intel Xeon Platinum 8573C, 5 visible logical CPUs; 60 decisions/symbol, all true, horizons 1/5/10/20):

| Symbols | Events | Time (s) | Events/sec | Peak RSS (MiB) |
|---:|---:|---:|---:|---:|
| 100 | 24,000 | 0.408 | 58,770 | 94.14 |
| 500 | 120,000 | 1.499 | 80,054 | 94.16 |
| 1,000 | 240,000 | 2.949 | 81,378 | 94.14 |

Benchmark measures pure per-symbol forward calculation and aggregation, not SQL read/write, API, database aggregation, cold container start or desktop MetaStock comparison. Not an end-to-end performance claim. Acceptance remains open for actual upstream fixture parity, role tests, migration/worker behavior, SQL vs NumPy aggregate parity, repeatable clean build, full pipeline and replay after new publication. The integration tests are provided to support those gates but not represented as passing.
