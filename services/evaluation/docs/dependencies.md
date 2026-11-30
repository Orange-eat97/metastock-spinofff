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
