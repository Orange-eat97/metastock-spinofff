# Backtest public SQL v1

All views filter jobs to succeeded; partial unavailable instruments have status/reason and no equity/fill/trade rows. USD numeric(38,12) for monetary values, session date exchange-local, UUID IDs. Exact types and nullability: see migration 001_initial.sql; normative keys are the private table PKs, shared contract v0.2. Additional columns: runs input_manifest/backend_version/build/dependency_digest, instrument_results price_basis, orders triggers. No private or upstream writes by readers.

- `backtest_read.runs_v1`: backtest_run_id, signal_run_id, market_revision, start_date, end_date, execution_config, config_hash, implementation_version, execution_semantics, currency, warnings, summary, input_manifest, backend_version, build, dependency_digest
- `backtest_read.instrument_results_v1`: backtest_run_id, instrument_id, status, reason, initial_cash, final_equity, open_quantity, realised_pnl, unrealised_pnl, trade_count, warnings, price_basis
- `backtest_read.orders_v1`: backtest_run_id, instrument_id, order_id, decision_session, side, quantity, status, reason, target_session, triggers
- `backtest_read.fills_v1`: backtest_run_id, instrument_id, fill_id, order_id, fill_session, side, quantity, price, fee
- `backtest_read.trades_v1`: backtest_run_id, instrument_id, trade_id, entry_fill_id, exit_fill_id, entry_session, exit_session, net_pnl, holding_sessions, exit_reason
- `backtest_read.equity_v1`: backtest_run_id, instrument_id, session_date, cash, quantity, mark_price, market_value, equity
- `backtest_read.backend_metrics_v1`: backtest_run_id, instrument_id, metric_name, value, unit, backend_version, status, reason

Order statuses filled/rejected/unfilled_end; reasons entry_signal, target, holding_limit, signal, insufficient_cash. Instrument unavailable reasons are stable quality codes in domain/quality.py and SQL reader. Backend metrics optional and empty initially.

```sql
SELECT instrument_id,session_date,cash,quantity,mark_price,market_value,equity
FROM backtest_read.equity_v1 WHERE backtest_run_id=$1 ORDER BY instrument_id,session_date;
```
