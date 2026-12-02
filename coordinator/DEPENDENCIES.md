# Coordinator dependency record — v0.3

No runtime or numerical dependency was added or upgraded. Existing dependency boundaries and lockfile are unchanged. The coordinator remains a control-plane CLI with an independent environment.

| Dependency | Existing pin | Purpose / boundary | Licence and verification |
|---|---|---|---|
| Python | 3.12 target (project requires >=3.12) | CLI, JSON, date validation, UUID/hash, orchestration | Python Software Foundation licence; tested here only on 3.13.5 |
| HTTPX | 0.28.1 | Service HTTP adapter, bounded responses; tests use HTTPX MockTransport | BSD-3-Clause per installed metadata; exact pin used in local tests |
| psycopg[binary] | 3.2.9 | Coordinator private persistence and published metadata reads only | Psycopg is distributed under LGPL-3.0; verify exact binary wheel and bundled native-library notices in target environment. Not installed/tested here |
| setuptools | >=75 (existing build backend) | Packaging only | Existing constraint; no new resolution or licence review performed |
| pytest | 9.0.2 in baseline root runner | Tests only | MIT per installed metadata; exact runner version used locally |

`requirements.lock` remains a **provisional direct-pin file**, not a complete platform-resolved or hash-locked dependency set. It must be installed and resolved in the isolated Python 3.12 target environment, and the lead must retain a freeze and successful `pip check`. No package downloads, provider access, numerical libraries, calendar dependencies, or database extensions were added. Full transitive licence/binary verification remains a release task, not evidence of completed compliance.

Replacement boundary: the existing `HTTP` and `Postgres` adapters are injected into `Engine`; tests use in-memory doubles and HTTPX's transport interface. A future replacement must preserve the envelope, by-key semantics, persisted attempt history, SQL view restrictions and exact revision/strategy lineage. No cross-service library imports.

## v0.4 increment

No dependencies added or updated. The presentation consumer uses the existing
psycopg driver plus standard-library CSV/path/JSON facilities; no Pandas,
Streamlit, model SDK or RAG dependency. Exact original direct pins and Dockerfile
are preserved. The current execution host has Python 3.13.5, HTTPX 0.28.1 and
pytest 9.0.2; Python 3.12, psycopg and PostgreSQL/Docker are unavailable.
The attempted Python 3.12 venv failed (command not found), so isolated install,
editable install and isolated `pip check` could not run. The read-only host
`pip check` failed on unrelated MoviePy/Pillow versions; no host packages were
changed. See QA_V04.md and qa/v04 logs. Lead must use the existing isolated
Python 3.12 environments before integration acceptance.
