# Quant Research Engine v0.3 — manual real-data UAT

**Target:** `v03/integration` at `60bbc39c94e1f85d2d928e38534052319995c2ed` (or a compatible later commit). This is a user test harness, not a product change or release acceptance. Python 3.12 standard library on Windows; service dependencies run inside the existing Docker images. No Codex or extra host Python packages needed. The script does not download prices itself; it exercises S1, S2 and the actual Coordinator and S4 Pack A. It reads only published SQL views in read-only transactions using existing service runtime roles. It never requests or upgrades verified action coverage, or starts a real-data backtest/forward-return job.

## 0. Prepare a separate local UAT project

Save `uat.py` in your repository root. Open PowerShell in the root. Check your branch and working tree; do not discard local Codex changes. If the existing integrated QA project is running, **stop it without deleting its volume** after confirming no active tests/jobs. The UAT project uses the same localhost ports, so only one stack can run at a time. Do not stop an active QA or benchmark run.

```powershell
git status --short
git branch --show-current
git rev-parse HEAD
# If necessary, and only with a clean/safe working tree:
git fetch origin
git switch v03/integration
git pull --ff-only origin v03/integration
# If the original v0.3 stack is running and idle:
docker compose -p metastock-quant-engine-v03 stop
# New independent UAT volume, same local ports; install optional Yahoo adapter:
./scripts/start-local.ps1 -ProjectName metastock-quant-engine-v03-uat -EnableYahoo
```

Do not run the destructive acceptance suites against the UAT volume. Do not use `down -v` unless you expressly intend to erase its data. The script checks the running project's published ports. It does not start or stop Docker itself. The existing `.env` is used by Compose; do not upload `.env`, service credentials or licensed market data. A distinct project name creates a distinct volume; keep the default UAT project name consistent between commands. If you choose another, supply `--project` to every online command.

**Online consent:** Yahoo's availability and data-use/storage rights are separate from yfinance's software licence. Only use `--allow-online` after confirming that this small local research test and storage of its data are permitted. Do not redistribute quotes or exports. No online command runs without this switch. Candidate tickers are not a verified current NYSE listing universe: S1 enforces its own metadata and action checks. A refusal is a UAT finding, not a reason to bypass restrictions. No automatic provider fallback or retry after ambiguous requests/rate limits.

## 1. UAT 1: 3-symbol, 30-completed-session ingestion

```powershell
py -3.12 uat.py smoke --allow-online
```

Default candidates: BRK-B, UBER, RBLX. S1 queries each separately, publishes each successful ingest strictly, then exports the accepted symbols at the final pinned revision. This allows one ticker's corporate-action/identity refusal to be recorded without automatically discarding other accepted results. No claim that the candidates are free of dividends or splits. Use `--tickers BRK-B,UBER,RBLX` to set candidates; `--as-of YYYY-MM-DD` to choose an exact completed NYSE session, otherwise S1's calendar chooses the latest completed session. The requested window is determined by trading sessions, not calendar days. Use a fresh UAT project to avoid a different source or incompatible existing range.

Review `uat-results/<run>/report.json`, `bars.csv`, `coverage.csv`, and saved job envelopes and terminal results. Verify full dates/rows and OHLCV against an independently obtained reference with the same price basis, exchange session, timezone and split convention. A successful ingestion is not proof of correctness. Record each rejected ticker and why; no missing data is silently filled. Stop for provider rate limit/auth/transient/system failure or uncertain transport; do not blindly rerun with new keys. Read the saved job ID or query `/v1/runs/by-key?operation=...&idempotency_key=...` on the relevant service before retrying. An already published revision is retained even if a later step fails.

## 2. UAT 2 and 3: indicator audit and Explorer batch

```powershell
py -3.12 uat.py screen --allow-online
```

Default: 12 candidate symbols, 300 completed NYSE sessions (enough for SMA200 and crossover warmup). For a first narrow trial use `--tickers BRK-B,UBER,RBLX`; then try 10–20 candidates if permitted. There is **no guarantee** 10–20 accepted symbols: S1 currently refuses action-bearing histories, unsupported identity, incomplete responses and ambiguous adjustments. Existing Yahoo series must overlap previous observations when extending history. The script never labels data verified. Each new invocation creates distinct jobs/strategies; use refresh for reusing existing versions.

The script submits actual S2 ASTs and uses the Coordinator container's `batch-screen` command for seven Explorers (one indicator audit plus six strategy tests) with both Explorer versions, same revision and same session. It requests Pack A and separately calculates daily indicator outputs across the selected history. The audit condition is deliberately `close > 0`, not a trading recommendation. The six conditions are RSI14<30; close>SMA50; SMA50 crosses above SMA200; ADX14>25; RSI14 crossing above 30 in the last five sessions; RSI14<40 AND ADX14>25. No expectation that any ticker must pass a given condition. An unavailable result is not false; compare the displayed reasons and warm-up history.

Files:

| File | Use |
|---|---|
| `report.json` | Status, accepted/refused symbols, dates, revision, immutable strategy versions, screening counts |
| `bars.csv`, `coverage.csv` | Published prices, source, basis, missing sessions and action-coverage status |
| `indicators.csv` | Daily close, SMA20/50/200, EMA20, RSI14, ATR14, ADX14, MACD line/signal/histogram |
| `screening.csv` | One status and outputs per Explorer/ticker, exact session and revision |
| `pack-a.csv` | Canonical Pack A metric values, status, units and reasons |
| `batch-config.json`, `coordinator-manifest.json` | Submitted config and actual orchestration lineage |
| `*-request.json`, `*-terminal.json` | API evidence for individual operations |

Compare all requested and accepted counts, inspect sample indicator outputs, compare exact threshold decisions and verify no unexpected unavailable latest-session entries. A zero-hit Explorer can be a valid result. If the Coordinator returns partial/running or fails, the script stops and retains the manifest/logs; inspect and resume that experiment rather than creating duplicate work.

## 3. Compare independent prices and MetaStock values

Prepare a reference CSV with **the exact same ticker/date keys** and lower-case headers matching the columns of our exports. Dates `YYYY-MM-DD`, numbers unformatted (no currency signs or commas), blank for undefined. The comparison deliberately reports missing keys on either side, duplicates as an error, and mismatched null values. Restrict both files to the same test window and tickers before comparing. Reference prices must have the same vendor/basis; export from MetaStock only if permitted. Compare indicators on identical OHLCV history and initialization; differing moving-average seeds or MACD definitions are not automatically code bugs.

```powershell
py -3.12 uat.py compare --actual "uat-results/<run>/bars.csv" --reference reference-bars.csv --diff price-differences.csv
py -3.12 uat.py compare --actual "uat-results/<run>/indicators.csv" --reference reference-indicators.csv --columns sma20,sma50,ema20,rsi14,atr14,adx14,macd_line,macd_signal,macd_hist --atol 0.000001 --rtol 0.000001 --diff indicator-differences.csv
```

Volume requires exact equality. The tolerance is a proposed numerical comparison starting point, not a universal MetaStock-equivalence threshold. Record reference source, export time, precision, adjustment method and warm-up convention. If the reference is rounded to fewer decimals, select and document an appropriate tolerance. Both blank values are counted separately, not numerical passes. Exit 0 means at least one numeric cell matched and there are no mismatches in supplied keys/columns; it is not a parity proof if the reference itself is wrong or incomplete. Exit 1 means comparison differences/no numeric evidence. Exit 2 means the script stopped/error.

## 4. UAT 4: refresh and repeat saved Explorers

After a completed screen run, reuse its report. Replace the example path with the actual path printed by the script. Ideally repeat after the next NYSE session has completed. Running on the same session tests no-op behaviour if the vendor data are unchanged.

```powershell
py -3.12 uat.py refresh --allow-online --previous "uat-results/<screen-run>/report.json"
```

Coordinator submits one refresh for the previously accepted universe, strictly publishes it once, pins the returned revision and runs the seven existing immutable strategy versions. Inspect `publication_unchanged`, `prior_revision`, `market_revision`, step keys, attempts and per-Explorer results. Same-day identical data should keep the existing revision; genuinely appended data should produce a new revision. No guarantee: a provider correction or action may cause safe refusal. The script audits the last N completed sessions (N from the initial screen run), while S1 retains its full history. If one ticker's refresh fails, strict batch refresh stops; do not relax `allow_partial` to get green output. Manual comparison remains necessary.

## 5. UAT 5: historical simulation — intentionally gated

Yahoo data remains `vendor_reported_unverified`, with unknown action coverage; S3 and Pack C must not simulate it as verified. Ordinary CSV exports are also not automatically eligible. The existing synthetic GOLD and expanded fixtures are the only trusted prototype test inputs, not actual stock histories. Real-data historical UAT awaits a permitted dataset and an implemented, tested action-verification path. To independently review the synthetic acceptance evidence, see the branch's `docs/qa/V03_ACCEPTANCE_REPORT.md`. This harness does not run destructive QA or alter eligibility rules.

## 6. Record and stop

A successful script reports `completed_for_review`, not "UAT passed." Save a human issue log with observed vs expected values, reproduction steps, run IDs, revision, severity and reference provenance. An accepted subset does not pass a 10–20-symbol coverage gate if fewer than ten are accepted. Preserve the report locally; do not commit licensed prices or credentials. When finished and jobs are idle:

```powershell
docker compose -p metastock-quant-engine-v03-uat stop
# Restore normal stack when needed; do not delete its volume:
./scripts/start-local.ps1
```

Verification of this harness: target API shapes, view columns, runtime grants, coordinator CLI, Docker entrypoint and provider constraints inspected from the exact repository commit; local syntax and CSV comparison tests run. Live Windows/Docker and Yahoo requests not executed in the authoring environment. This is a UAT tool for the user to execute, not additional QA evidence.
