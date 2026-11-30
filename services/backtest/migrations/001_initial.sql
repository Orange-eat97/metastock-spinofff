-- Run as backtest_owner, after infra creates roles/schemas and grants upstream views.
BEGIN;
CREATE SCHEMA IF NOT EXISTS backtest_private;
CREATE SCHEMA IF NOT EXISTS backtest_read;
REVOKE ALL ON SCHEMA backtest_private,backtest_read FROM PUBLIC;
CREATE TABLE backtest_private.jobs (
 run_id uuid PRIMARY KEY, operation text NOT NULL CHECK(operation='backtests'),
 idempotency_key text NOT NULL, request_id uuid NOT NULL, canonical_payload jsonb NOT NULL,
 request_hash text NOT NULL, status text NOT NULL CHECK(status IN ('pending','running','succeeded','failed')),
 submitted_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz,
 worker_token uuid, heartbeat_at timestamptz, result_ids jsonb NOT NULL DEFAULT '{}',
 warnings jsonb NOT NULL DEFAULT '[]', error jsonb, summary jsonb NOT NULL DEFAULT '{}',
 UNIQUE(operation,idempotency_key)
);
CREATE INDEX jobs_pending ON backtest_private.jobs(submitted_at,run_id) WHERE status='pending';
CREATE TABLE backtest_private.runs (backtest_run_id uuid PRIMARY KEY REFERENCES backtest_private.jobs(run_id), signal_run_id uuid NOT NULL, market_revision bigint NOT NULL, start_date date NOT NULL, end_date date NOT NULL, execution_config jsonb NOT NULL, config_hash text NOT NULL, implementation_version text NOT NULL, execution_semantics text NOT NULL, currency text NOT NULL, warnings jsonb NOT NULL, summary jsonb NOT NULL, input_manifest jsonb NOT NULL, backend_version text NOT NULL, build text NOT NULL, dependency_digest text NOT NULL);
CREATE TABLE backtest_private.instrument_results (backtest_run_id uuid NOT NULL REFERENCES backtest_private.jobs(run_id), instrument_id bigint NOT NULL, status text NOT NULL CHECK(status IN ('succeeded','unavailable')), reason text, initial_cash numeric(38,12) NOT NULL, final_equity numeric(38,12), open_quantity bigint, realised_pnl numeric(38,12), unrealised_pnl numeric(38,12), trade_count bigint, warnings jsonb NOT NULL, price_basis text, PRIMARY KEY(backtest_run_id,instrument_id));
CREATE TABLE backtest_private.orders (backtest_run_id uuid NOT NULL, instrument_id bigint NOT NULL, order_id uuid NOT NULL, decision_session date NOT NULL, side text NOT NULL CHECK(side IN ('buy','sell')), quantity bigint NOT NULL CHECK(quantity>0), status text NOT NULL CHECK(status IN ('filled','rejected','unfilled_end')), reason text, target_session date, triggers jsonb NOT NULL, PRIMARY KEY(backtest_run_id,order_id), FOREIGN KEY(backtest_run_id,instrument_id) REFERENCES backtest_private.instrument_results(backtest_run_id,instrument_id));
CREATE TABLE backtest_private.fills (backtest_run_id uuid NOT NULL, instrument_id bigint NOT NULL, fill_id uuid NOT NULL, order_id uuid NOT NULL, fill_session date NOT NULL, side text NOT NULL CHECK(side IN ('buy','sell')), quantity bigint NOT NULL CHECK(quantity>0), price numeric(38,12) NOT NULL CHECK(price>0), fee numeric(38,12) NOT NULL CHECK(fee>=0), PRIMARY KEY(backtest_run_id,fill_id), UNIQUE(backtest_run_id,order_id), FOREIGN KEY(backtest_run_id,order_id) REFERENCES backtest_private.orders(backtest_run_id,order_id), FOREIGN KEY(backtest_run_id,instrument_id) REFERENCES backtest_private.instrument_results(backtest_run_id,instrument_id));
CREATE TABLE backtest_private.trades (backtest_run_id uuid NOT NULL, instrument_id bigint NOT NULL, trade_id uuid NOT NULL, entry_fill_id uuid NOT NULL, exit_fill_id uuid NOT NULL, entry_session date NOT NULL, exit_session date NOT NULL, net_pnl numeric(38,12) NOT NULL, holding_sessions bigint NOT NULL CHECK(holding_sessions>0), exit_reason text NOT NULL, PRIMARY KEY(backtest_run_id,trade_id), UNIQUE(backtest_run_id,entry_fill_id), UNIQUE(backtest_run_id,exit_fill_id), FOREIGN KEY(backtest_run_id,entry_fill_id) REFERENCES backtest_private.fills(backtest_run_id,fill_id), FOREIGN KEY(backtest_run_id,exit_fill_id) REFERENCES backtest_private.fills(backtest_run_id,fill_id), FOREIGN KEY(backtest_run_id,instrument_id) REFERENCES backtest_private.instrument_results(backtest_run_id,instrument_id));
CREATE TABLE backtest_private.equity (backtest_run_id uuid NOT NULL, instrument_id bigint NOT NULL, session_date date NOT NULL, cash numeric(38,12) NOT NULL CHECK(cash>=0), quantity bigint NOT NULL CHECK(quantity>=0), mark_price numeric(38,12) NOT NULL CHECK(mark_price>0), market_value numeric(38,12) NOT NULL, equity numeric(38,12) NOT NULL, PRIMARY KEY(backtest_run_id,instrument_id,session_date), FOREIGN KEY(backtest_run_id,instrument_id) REFERENCES backtest_private.instrument_results(backtest_run_id,instrument_id));
CREATE TABLE backtest_private.backend_metrics (backtest_run_id uuid NOT NULL, instrument_id bigint NOT NULL, metric_name text NOT NULL, value float8, unit text NOT NULL, backend_version text NOT NULL, status text NOT NULL, reason text, PRIMARY KEY(backtest_run_id,instrument_id,metric_name), FOREIGN KEY(backtest_run_id,instrument_id) REFERENCES backtest_private.instrument_results(backtest_run_id,instrument_id));
CREATE VIEW backtest_read.runs_v1 AS SELECT a.backtest_run_id,a.signal_run_id,a.market_revision,a.start_date,a.end_date,a.execution_config,a.config_hash,a.implementation_version,a.execution_semantics,a.currency,a.warnings,a.summary,a.input_manifest,a.backend_version,a.build,a.dependency_digest FROM backtest_private.runs a JOIN backtest_private.jobs j ON j.run_id=a.backtest_run_id WHERE j.status='succeeded';
CREATE VIEW backtest_read.instrument_results_v1 AS SELECT a.backtest_run_id,a.instrument_id,a.status,a.reason,a.initial_cash,a.final_equity,a.open_quantity,a.realised_pnl,a.unrealised_pnl,a.trade_count,a.warnings,a.price_basis FROM backtest_private.instrument_results a JOIN backtest_private.jobs j ON j.run_id=a.backtest_run_id WHERE j.status='succeeded';
CREATE VIEW backtest_read.orders_v1 AS SELECT a.backtest_run_id,a.instrument_id,a.order_id,a.decision_session,a.side,a.quantity,a.status,a.reason,a.target_session,a.triggers FROM backtest_private.orders a JOIN backtest_private.jobs j ON j.run_id=a.backtest_run_id WHERE j.status='succeeded';
CREATE VIEW backtest_read.fills_v1 AS SELECT a.backtest_run_id,a.instrument_id,a.fill_id,a.order_id,a.fill_session,a.side,a.quantity,a.price,a.fee FROM backtest_private.fills a JOIN backtest_private.jobs j ON j.run_id=a.backtest_run_id WHERE j.status='succeeded';
CREATE VIEW backtest_read.trades_v1 AS SELECT a.backtest_run_id,a.instrument_id,a.trade_id,a.entry_fill_id,a.exit_fill_id,a.entry_session,a.exit_session,a.net_pnl,a.holding_sessions,a.exit_reason FROM backtest_private.trades a JOIN backtest_private.jobs j ON j.run_id=a.backtest_run_id WHERE j.status='succeeded';
CREATE VIEW backtest_read.equity_v1 AS SELECT a.backtest_run_id,a.instrument_id,a.session_date,a.cash,a.quantity,a.mark_price,a.market_value,a.equity FROM backtest_private.equity a JOIN backtest_private.jobs j ON j.run_id=a.backtest_run_id WHERE j.status='succeeded';
CREATE VIEW backtest_read.backend_metrics_v1 AS SELECT a.backtest_run_id,a.instrument_id,a.metric_name,a.value,a.unit,a.backend_version,a.status,a.reason FROM backtest_private.backend_metrics a JOIN backtest_private.jobs j ON j.run_id=a.backtest_run_id WHERE j.status='succeeded';
GRANT USAGE ON SCHEMA backtest_private,backtest_read TO backtest_runtime;
GRANT SELECT,INSERT,UPDATE ON backtest_private.jobs TO backtest_runtime;
GRANT SELECT,INSERT ON backtest_private.runs,backtest_private.instrument_results,backtest_private.orders,backtest_private.fills,backtest_private.trades,backtest_private.equity,backtest_private.backend_metrics TO backtest_runtime;
GRANT USAGE ON SCHEMA backtest_read TO evaluation_runtime,coordinator_runtime;
GRANT SELECT ON backtest_read.runs_v1 TO backtest_runtime,evaluation_runtime;
GRANT SELECT ON backtest_read.instrument_results_v1 TO backtest_runtime,evaluation_runtime;
GRANT SELECT ON backtest_read.orders_v1 TO backtest_runtime,evaluation_runtime;
GRANT SELECT ON backtest_read.fills_v1 TO backtest_runtime,evaluation_runtime;
GRANT SELECT ON backtest_read.trades_v1 TO backtest_runtime,evaluation_runtime;
GRANT SELECT ON backtest_read.equity_v1 TO backtest_runtime,evaluation_runtime;
GRANT SELECT ON backtest_read.backend_metrics_v1 TO backtest_runtime,evaluation_runtime;
GRANT SELECT ON backtest_read.runs_v1 TO coordinator_runtime;
COMMIT;
