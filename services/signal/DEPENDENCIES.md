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
