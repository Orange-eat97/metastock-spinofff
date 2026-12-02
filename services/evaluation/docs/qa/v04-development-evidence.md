# S4 v0.4 — sanitized development QA evidence

Publication record: original development baseline 193b70fa27276ae2d0b72c2a9883bdf13021bb79.
The implementation-only evaluation tree reconstructed on GitHub matches the delivered local tree exactly: 0c334dfc46f4aa652bdeb059b8c0ef69b378b835.
Original patch SHA-256: 5c79df9573b11dfd0631cdc77089d03f0d8d1a45094967571e7d7197041e7d81.
Original QA archive SHA-256: cff222c1a041f722581d4c576f8227e68da6a5327d4bd7e7267eca00a9eb7b78.

These are sanitized excerpts and parsed totals from the original QA archive, not newly executed tests during publication. Machine hostnames, absolute local paths and pip cache messages are omitted. No credentials, actual market data or database dumps are included. See ../v04-price-series.md for test oracles, commands and limitations. That handoff describes the earlier local-only development phase; subsequent feature-branch publication has now been authorized.

## Console evidence (pytest)

```text
baseline.txt: 35 passed in 0.13s
candidate-first.txt: 81 passed in 0.16s
candidate.txt: 86 passed in 0.19s
clean-apply.txt: 86 passed in 0.20s
baseline-integration.txt:
SKIPPED [1] tests/integration/test_postgres.py:9: could not import 'psycopg': No module named 'psycopg'
1 skipped in 0.03s
integration.txt:
SKIPPED [1] tests/integration/test_postgres.py:9: could not import 'psycopg': No module named 'psycopg'
1 skipped in 0.01s
integration exit: 5
```

JUnit parsed totals (repetitions are not added to the distinct test count):

| Original report | Tests | Failures | Errors | Skipped | Seconds |
|---|---:|---:|---:|---:|---:|
| baseline.xml | 35 | 0 | 0 | 0 | .129 |
| candidate-first.xml | 81 | 0 | 0 | 0 | .158 |
| candidate.xml | 86 | 0 | 0 | 0 | .189 |
| clean-apply.xml | 86 | 0 | 0 | 0 | .198 |
| integration.xml | 1 | 0 | 0 | 1 | .013 |

The integration skip is at module collection, not one executed DB test. Baseline five and candidate seven DB cases were not executed. Candidate distinct unit/contract count: 86, including 51 additions. Compileall, clean application and git diff --check passed in development.

## Dependency evidence

```text
ERROR: Could not find a version that satisfies the requirement psycopg==3.2.10 (from versions: none)
ERROR: No matching distribution found for psycopg==3.2.10
moviepy 2.2.1 has requirement pillow<12.0,>=9.2.0, but you have pillow 12.3.0.
pip check exit: 1
```

Python 3.13 shared environment, not the required isolated Python 3.12 installation. Locked dependency installation and PostgreSQL 17 are unverified. The shared environment conflict is unrelated to S4's lockfile, not a passing dependency check.

## Original synthetic benchmark JSON

```json
{"service":"S4","symbols":100,"years":1,"decision_sessions":252,"horizons":[1,5,10,20],"events":100800,"seconds":0.656,"events_per_second":153611,"peak_rss_mib":95.64}
{"service":"S4","mode":"price_series","symbols":100,"years":1,"decision_sessions":252,"horizons":[1,5,10,20],"events":100800,"seconds":0.684,"events_per_second":147293,"peak_rss_mib":95.15}
{"service":"S4","mode":"strict","symbols":100,"years":1,"decision_sessions":252,"horizons":[1,5,10,20],"events":100800,"seconds":0.715,"events_per_second":141013,"peak_rss_mib":95.14}
```

One repetition per mode. CPU-only synthetic kernel; no SQL/API/persistence timing or live price data. Not a throughput guarantee.

## Remaining acceptance

Required isolated Python 3.12 and PG17, seven disposable integration cases, Docker build, upstream S1/S3 v0.4 manifest compatibility, live historical h1/h5/h10/h20 audit, live worker kill/stopped upstream/clone upgrade and root integrated E2E remain unexecuted. No live UAT or production database was touched. Full acceptance is pending lead review.
