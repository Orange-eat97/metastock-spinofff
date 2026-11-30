# Dependency review (provisional)

Python 3.12, PostgreSQL 17; service-local proposed exact pins in requirements.lock.
Primary packages: NumPy (BSD-3-Clause; arrays), TA-Lib Python wrapper (BSD;
bundled native core BSD; indicator kernels), FastAPI (MIT; HTTP),
Pydantic (MIT; validation, native Rust core), psycopg (LGPL-3.0;
binary distribution bundles native libpq dependencies), Uvicorn (BSD-3-Clause;
ASGI), pytest (MIT; tests), HTTPX (BSD-3-Clause; test client).
Transitively pinned dependencies include Starlette, AnyIO, typing and
packaging helpers; confirm wheel availability, exact transitive resolution,
native component notices and licences from installed metadata before
distribution. No licence/legal approval or working installation is claimed.
The ports and fixture backend enable replacement tests; semantic changes
require a new explorer version. No external provider or paid dependency.

## v0.3 delta

No dependency or lockfile changes. Retain TA-Lib 0.6.8 and NumPy 2.2.6 in
Python 3.12. New TA-Lib kernels use existing bundled core; event operations use
NumPy (Wilder recurrence is intentionally minimal). No Pandas TA Classic,
Stock Indicators or .NET adopted: optional RVI/SMI compatibility spikes were
not installation-tested and neither indicator is advertised. The v0.2 lead
reported a working Windows install; this environment is Python 3.13 and does
not have the pinned TA-Lib/psycopg wheels or PostgreSQL. See docs/V03_QA.md for
actual commands and blocked acceptance checks.
