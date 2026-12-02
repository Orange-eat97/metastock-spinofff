# S4 metric dictionary — metrics-1

Canonical values are finite float8. Returns/exposure/rates/drawdown are fractions, USD amounts are not percentages, counts are stored as float8 with `unit=count`; `sample_count` is the actual denominator or sample count. Undefined/not_available is NULL plus reason, never a fabricated zero. Metric names and horizon keys are stable for this set. Numeric calculations use NumPy float64 on canonical published numeric values. Comparisons use exact metadata, not approximate financial equivalence.

## Pack A — as-of screening

| Name | Definition |
|---|---|
| requested_count, passed_count, rejected_count, unavailable_count | Counts of exact requested population/status |
| available_count | passed + rejected |
| coverage | available / requested |
| match_rate | passed / available |
| universe_match_rate | passed / requested |
| condition.`node_id`.true_count, false_count, unknown_count | Boolean condition counts, unknown includes missing per-instrument diagnostic |
| condition.`node_id`.pass_rate | true / known |
| condition.`node_id`.rejected_failed_count | Known false among rejected; failures overlap |
| condition_diagnostics | not_available when no published Boolean condition rows |

A screen is not a labelled classification experiment. Historical signal frequency is optional and not implemented. Numeric near-miss diagnostics and recall are not defined.

## Pack C — forward event research

For every known true entry on t, retain an event for each horizon h: entry at expected t+1 open, endpoint t+h close. R = close/end divided by open/entry minus 1; MFE and MAE use maximum high/minimum low across the whole interval divided by entry open minus 1. Signed excursions, not guaranteed fills. No fees, no synthetic bars, no zero-volume entry. Every intervening bar is required, action coverage verified for interval, known action excludes event. Vendor split-adjusted results use hypothetical vendor-price units. Repeated consecutive/overlapping observations are retained; descriptive, event-weighted, no significance or predictive claims. False baseline and benchmarks not implemented.

| Name | Definition |
|---|---|
| event_count | All known true events at this horizon |
| valid_count, unavailable_count, right_censored_count | Partition by event status |
| coverage | valid / event_count |
| mean, median, p10, p90 | Valid returns; quantiles linear interpolation |
| sample_std | Sample standard deviation (n >= 2) |
| hit_rate | Strictly positive return / valid count |
| mean_mfe, mean_mae | Arithmetic mean of signed excursions |
| unknown_signal_count | Unknown expected decision-session signals, not false; horizon 0 |
| missing_calendar_instrument_count | Symbols without an applicable session grid; horizon 0, universe only |

Universe metrics aggregate all valid events via SQL; per-instrument metrics use the same definitions via NumPy. Entry/endpoint dates and original canonical prices are stored when known and valid, even for unavailable/censored events. Forward return evidence remains private until publication. No recalculation using the latest dataset.

## Pack B — independent hypothetical simulations

| Name | Definition |
|---|---|
| total_return | Final marked equity / initial cash - 1 |
| total_pnl | Final marked equity - initial cash (USD) |
| realised_pnl, unrealised_pnl | Canonical S3 fields (USD) |
| max_drawdown | Maximum positive magnitude (running peak - equity) / peak; include initial cash |
| annualized_volatility | Sample daily return std × sqrt(252); first prior equity is initial cash |
| sharpe | Mean daily return / sample std × sqrt(252); RF=0, at least two returns, nonzero std |
| closed_trade_count, open_position_count | Closed trades only; final quantity > 0 indicates one open position |
| win_rate | Closed trades with net P&L > 0 / closed trades |
| expectancy | Mean closed net P&L in USD |
| profit_factor | Sum winners / absolute sum losers; no losers means undefined |
| average_holding_sessions | Mean closed trade holding sessions |
| exposure | Closes with positive quantity / observed valid closes |
| backend.`name` | Optional S3-native value, original unit and backend version in provenance, not canonical formula |
| valid_count, unavailable_count | Independent instrument simulation status counts, universe scope |
| mean_instrument_return, median_instrument_return, p10_instrument_return, p90_instrument_return | Distribution of valid instrument returns, not combined equity |
| total_closed_trade_count | Count across valid independent instruments, not a shared-capital portfolio |

No daily-return arrays in API; internally derived from canonical equity. No trades -> count zero, trade ratios undefined. Flat equity with enough observations -> volatility zero, Sharpe undefined. All winners -> profit factor undefined; all losers -> zero. Partial universe explicit. No CAGR, Sortino, Calmar, benchmark or portfolio aggregation in this implementation.

## v0.4 opt-in price-series policy

`metrics-1` definitions and strict outputs are unchanged. Only explicit `price_series` permits the recognized unverified/declared adjusted bases and bypasses verified-action coverage and action-window refusal. It retains all expected-session, structural, price/source consistency, entry volume, censoring and delisting checks. Unknown arbitrary bases remain unsupported. Source mismatch is treated as `missing_or_invalid_bar` on affected windows. An observed 100-to-50 price move is a mathematical -0.5 return, not a shareholder-loss calculation.

Pack C opt-in also emits `mean_instrument_return` at universe scope per horizon: the arithmetic mean of the per-instrument means with at least one valid event, `sample_count` = number of such instruments, NULL/`zero_denominator` when none. `mean` remains the event-weighted mean over valid events. Neither is portfolio performance. All strict metric row names/counts remain as before. Existing JSON provenance supplies `research_mode`, basis/source (direct or run-config reference), revision, versions and limitations.
