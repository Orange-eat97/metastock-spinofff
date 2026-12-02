# S2 function compatibility — v0.4 (v0.3 engine preserved)

Source: original RAG validator at `34928954d9f4bb0eb9ce98f6df577be88b5a99d2`; its allowlist was inspected, along with the function-card tree and relevant Atan/Cos/Sin/Stoch/Wilders/ValueWhen/Alert/RVI/StochMomentum cards. The source is not an executable parity corpus. Missing card IDs are null in the machine-readable mapping rather than invented. All 50 names are tracked.

**35 target names have code paths; 13 are deferred and 2 optional spikes are unimplemented.** This is implementation coverage, not acceptance or MetaStock equivalence. The integration lead’s v0.3 acceptance report and offline-s2.xml (106 passed, including every TA-Lib wrapper) supersede the original agent-local pending flags for engine tests only. No independent MetaStock comparison was run. See V03_QA.md for the original agent results and V04_QA.md for current results.

| Old name | Engine target | Scope / deviation | QA |
|---|---|---|---|
| RSI | rsi(close,n) | TA-Lib seed and flat RSI=0 | v03_integrated_engine_tests_passed |
| Mov | sma(x,n), ema(x,n), wma(x,n), trima(x,n) | Only simple/exponential/weighted/triangular; WMA/TRIMA n>=2 | v03_integrated_engine_tests_passed |
| Cross | cross_above(a,b) | Previous <=, current >; reverse via cross_below | v03_integrated_engine_tests_passed |
| Ref | lag(x,n) | Ref(x,-n); no future offset | v03_integrated_engine_tests_passed |
| HHV | rolling_max(x,n) | Complete trailing window | v03_integrated_engine_tests_passed |
| LLV | rolling_min(x,n) | Complete trailing window | v03_integrated_engine_tests_passed |
| MACD | macd_line/signal/hist(x,fast,slow,signal) | Explicit periods; common TA-Lib MACD seed/warmup | v03_integrated_engine_tests_passed |
| If | if_else(c,a,b) | Known condition; selected branch only | v03_integrated_engine_tests_passed |
| Abs | abs(x) | Absolute value | v03_integrated_engine_tests_passed |
| Sum | rolling_sum(x,n), count_true(c,n) | Strict complete window, true=1 false=0 | v03_integrated_engine_tests_passed |
| ROC | roc(x,n); sub(x,lag(x,n)) | Percent vs point change; zero denominator unknown | v03_integrated_engine_tests_passed |
| ATR | atr(high,low,close,n) | Native ATR seed | v03_integrated_engine_tests_passed |
| Max | maximum(a,b) | Elementwise, not rolling | v03_integrated_engine_tests_passed |
| Min | minimum(a,b) | Elementwise, not rolling | v03_integrated_engine_tests_passed |
| Cum | cum(x) | Full contiguous segment; reset on unknown | v03_integrated_engine_tests_passed |
| ValueWhen | value_when(n,c,x) | Nth true event; missing selected value retained; unknown condition resets | v03_integrated_engine_tests_passed |
| BarsSince | bars_since(c) | True bar=0; before first event unknown | v03_integrated_engine_tests_passed |
| LastValue | — | deferred: historical use may leak future; use reporting/as-of | not_applicable |
| ADX | adx(high,low,close,n) | n>=2; lookback 2n-1 | v03_integrated_engine_tests_passed |
| Alert | recent_event(c,n) | Current-inclusive n-session full-known window | v03_integrated_engine_tests_passed |
| AroonDown | aroon_down(high,low,n) | n>=2; AROON down first output | v03_integrated_engine_tests_passed |
| AroonUp | aroon_up(high,low,n) | n>=2; AROON up second output | v03_integrated_engine_tests_passed |
| ATAN | atan2(y,x) | New engine angle; card Y-like then X-like, units ambiguous; NumPy (0,0) convention | v03_integrated_engine_tests_passed |
| BBandBot | bollinger_lower(x,n,k) | SMA, symmetric positive multiplier, population std | v03_integrated_engine_tests_passed |
| BBandTop | bollinger_upper(x,n,k) | SMA, symmetric positive multiplier, population std | v03_integrated_engine_tests_passed |
| Cos | cos(x) | Radian input; card does not specify unit | v03_integrated_engine_tests_passed |
| Divergence | — | deferred: ZigZag/repainting risk | not_applicable |
| Fml | — | deferred: stored expression references | not_applicable |
| FmlVar | — | deferred: named intermediates | not_applicable |
| Input | — | deferred: UI parameter prompts; use AST literals | not_applicable |
| MDI | minus_di(high,low,close,n) | n>=2; MINUS_DI native seed | v03_integrated_engine_tests_passed |
| PDI | plus_di(high,low,close,n) | n>=2; PLUS_DI native seed | v03_integrated_engine_tests_passed |
| Peak | — | deferred: confirmed swing semantics required | not_applicable |
| PeakBars | — | deferred: confirmed swing semantics required | not_applicable |
| RVI | — | optional spike blocked: Relative Volatility Index not Relative Vigor Index; no verified library | not_applicable |
| Security | — | deferred: cross-instrument access and causality | not_applicable |
| Sin | sin(x) | Radian input; card does not specify unit | v03_integrated_engine_tests_passed |
| Sqrt | sqrt(x) | Negative input undefined | v03_integrated_engine_tests_passed |
| Stdev | rolling_std(x,n) | Population ddof=0 | v03_integrated_engine_tests_passed |
| Stoch | stoch_k/stoch_d(high,low,close,fast_k,slow_k,slow_d) | SMA slowing and D; choose slow_d=1 for main K without extra D warmup; card specifies only K and slowing | v03_integrated_engine_tests_passed |
| StochMomentum | — | optional spike blocked: SMI not STOCH or STOCHRSI; no verified library | not_applicable |
| Trough | — | deferred: confirmed swing semantics required | not_applicable |
| TroughBars | — | deferred: confirmed swing semantics required | not_applicable |
| Typical | typical(high,low,close) | TYPPRICE=(H+L+C)/3 | v03_integrated_engine_tests_passed |
| Var | variance(x,n) | Population variance; n=1 -> 0 | v03_integrated_engine_tests_passed |
| Wilders | wilders(x,n) | Mean seed n; alpha=1/n; n=1 identity; reset gaps | v03_integrated_engine_tests_passed |
| WillR | willr(high,low,close,n) | n>=2; TA-Lib zero-range convention 0 (v0.3 integrated test passed) | v03_integrated_engine_tests_passed |
| WriteIf | — | deferred: reporting text, not numeric AST | not_applicable |
| WriteVal | — | deferred: reporting text, not numeric AST | not_applicable |
| Zig | — | deferred: repainting prohibited | not_applicable |

## Exact engine conventions

Explorer-1 registry, hash and default discovery remain unchanged. Explorer-2 is explicit; aliases in discovery are descriptive only. The old AST cannot parse MetaStock syntax. Periods are literal integers 1–2000 unless the kernel requires >=2; no future lag or dynamic periods. All Boolean outputs use strict unknown propagation. No new price-basis/action eligibility rules.

TA-Lib compatibility=0; unstable periods EMA, RSI, ATR, ADX, PLUS_DI and MINUS_DI reset to zero. New wrappers call only allowlisted package functions. ADX lookback 2n−1; AROON and DI n; WMA/TRIMA/VAR/WILLR n−1; typical 0; stochastic fast_k+slow_k+slow_d−3 for both named outputs. Native zero-range stochastic/WILLR and directional indicators expected 0, pending pinned-library verification. ROC denominator zero remains unknown. Direct abstract lookback and parity tests must pass before release.

Event windows and cumulative operations work within finite contiguous expected-session segments. A missing market bar masks every node. `value_when` resets on unknown condition, not irrelevant non-event value; a true event with unknown value occupies its ordinal slot, carrying unknown until displaced. `count_true`/`recent_event` require a fully known window. `bars_since`/`value_when` before enough events are warmup. Cum overflow is undefined; no fabricated reset. Wilders uses an arithmetic mean seed and causal recurrence; no new dependency. `atan2(y,x)` is radians, with NumPy zero-vector convention; sin/cos accept radians.

Optional Round and candlestick pilots are not implemented; no new complement library adopted. RVI and SMI were not installation-tested (unavailable dependencies/network), so no coverage claim. For later spikes compare formulas, licence, seeds, gaps, causality, clean Windows/Linux installs and overhead before adoption.

The full per-name metadata, required fields, test references and parity state are in `function-mapping.json`.

## Generator contract

`docs/function-mapping.json` retains the original inventory, card IDs and documented deviations. The deterministic registry descriptors, ordered argument types, literal bounds, AST shapes and per-target v0.3 JUnit evidence are generated by `PYTHONPATH=src python scripts/build_function_manifest.py`; CI can use `--check`. Only canonical engine calls are executable. The `mapping_kind` labels identify subsets/approximations, not verified MetaStock equivalence; deferred and optional entries have no engine targets. Existing `/v1/functions` defaults and both versioned registries remain unchanged.
