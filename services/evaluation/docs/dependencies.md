# Dependency register

Linux Python 3.12 target, Python 3.13.5 used for available local tests. Candidate exact pins in requirements.lock; a full fresh installation, Docker image and PostgreSQL integration remain unverified. Base tag pinned, image digest still to be captured by infra. No shared lockfile or S3 library dependency.

| Dependency | Role | Licence (review before distribution) |
|---|---|---|
| FastAPI, Starlette, Pydantic/pydantic-core | HTTP, validation | MIT / BSD-3-Clause (Starlette) |
| NumPy | Vectorized reductions, expected-grid windows | BSD-3-Clause, bundled native library notices apply |
| psycopg / psycopg-binary | PostgreSQL SQL client | LGPL-3.0; binary bundle notices apply |
| Uvicorn | ASGI server | BSD-3-Clause |
| AnyIO, typing-extensions, typing-inspection, annotated-types, annotated-doc, h11, idna, click | Transitive runtime | MIT/BSD/PSF as applicable; verify installed package notices |
| pytest, HTTPX and test transitive dependencies | Testing only | MIT/BSD/Apache as applicable; verify installed package notices |

Replacement plan: retain the published schemas and metrics-1 definitions, use the hand-calculated fixtures and SQL/NumPy parity checks, then change local adapter only. This register is a preliminary licence inventory, not a legal review or redistribution approval.

## v0.4 increment

No dependency or lockfile changes. Application version 0.4.0; canonical `metrics-1` unchanged. The local development runtime was Python 3.13.5, NumPy 2.3.5, Pydantic 2.13.5, FastAPI 0.128.2 and pytest 9.0.2. Python 3.12 and PostgreSQL/psycopg are not installed in this sandbox. Offline lock installation dry-run failed on psycopg; shared `pip check` failed on unrelated MoviePy/Pillow constraints. A fresh isolated 3.12 environment with the existing lock remains a required acceptance gate. The integrated v0.3 report documents successful prior isolated dependency tests; those are not v0.4 evidence.
