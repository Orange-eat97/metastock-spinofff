# Quant Research Engine v0.3 UAT execution summary

Date: 1 December 2026 (Asia/Singapore)
Branch: `v03/integration`
Commit: `193b70fa27276ae2d0b72c2a9883bdf13021bb79`
Supplied archive SHA-256: `5BEE6B7E45005CFC07E6F4BDE32C350D85B933D684ADF00F49A5D004B29E5859`
UAT project: `metastock-quant-engine-v03-uat`

This is an executed UAT record, not a product release-acceptance claim. Yahoo
data retain `vendor_reported_unverified` basis and unknown action coverage.

## Results

| UAT | Status | Actual result |
|---|---|---|
| 1: 3-symbol/30-session ingest | Completed for review | BRK-B, UBER and RBLX accepted; 90 bars over 30 completed XNYS sessions, 2026-10-19 through 2026-11-30; final revision 3; zero missing sessions. |
| 2/3: indicators and Explorer batch | Completed for review with finding | 11 of 12 candidates accepted over 300 sessions, 2025-09-22 through 2026-11-30; CVNA safely refused with `ACTION_RECONCILIATION_REQUIRED`; revision 14; 3,300 bars, 3,300 indicator rows, 77 screening rows and 63 Pack A rows. |
| 4: refresh/repeat | Completed for review | Same-session refresh retained revision 14 with `publication_unchanged=true`; the 11-symbol universe and seven immutable strategy versions were reused; all 77 decisions matched the prior run. |
| Independent price/MetaStock comparison | Unexecuted | No independent reference CSV or licensed MetaStock export was supplied. A self-comparison would not provide independent evidence. |
| 5: real-data historical simulation | Intentionally gated | No S3 or Pack C work was submitted. The UAT database contained zero backtest jobs. |

No provider rate-limit, authentication, transport or system failure occurred.

## Explorer results

| Explorer | Passed | Rejected | Unavailable |
|---|---:|---:|---:|
| Indicator audit (`close > 0`) | 11 | 0 | 0 |
| RSI14 < 30 | 0 | 11 | 0 |
| Close > SMA50 | 6 | 5 | 0 |
| SMA50 crosses above SMA200 | 0 | 11 | 0 |
| ADX14 > 25 | 3 | 8 | 0 |
| RSI14 recent cross above 30 | 3 | 8 | 0 |
| RSI14 < 40 and ADX14 > 25 | 1 | 10 | 0 |

An independent threshold audit recalculated all 77 latest-session decisions from
the exported indicator series and found zero mismatches.

## Findings

1. CVNA's 300-session Yahoo history included a corporate action. S1 refused it
   with `ACTION_RECONCILIATION_REQUIRED`. The action gate was not bypassed.
2. Each Explorer's Pack A result contains eight `ok` metrics and one
   `condition_diagnostics` metric with `not_available/missing_input` (56 `ok`,
   7 `not_available` total). The supplied harness does not request Coordinator
   diagnostics, so the missing input is reproducible from its submitted config.
3. All 11 accepted coverage rows show 300 expected/present sessions, zero
   missing sessions, Yahoo source, verified calendar, unknown action coverage
   and `vendor_reported_unverified` price basis.

## Lineage and safety checks

- Coordinator experiments: 2 (initial batch and refresh/repeat).
- Immutable strategy versions: 7; refresh created no replacement versions.
- UAT database head: revision 14.
- Backtest jobs: 0. Evaluation jobs: 14 Pack A jobs.
- All service job queues were idle before shutdown.
- The UAT containers were stopped without deleting their volume.
- The normal `metastock-quant-engine-v03` stack was restored on its preserved
  volume and reported ready.

## Artifact locations

- UAT 1: `20261201-220823-b2c2216e/`
- UAT 2/3: `20261201-220855-b0c16bce/`
- UAT 4: `20261201-221040-86b0bc2d/`

The result directories contain reports, bars, coverage, indicators, screening,
Pack A metrics, API envelopes and Coordinator lineage. They contain real Yahoo
market data and must not be committed or redistributed.
