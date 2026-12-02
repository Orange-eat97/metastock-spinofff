-- Additional synthetic symbols only. Never install on a live/shared DB.
-- i=10 GOLD-shaped unverified/action-bearing, 11 split-shaped, 12 mixed source,
-- 13 zero entry volume, 14 gap, 15 unsupported basis, 16 mixed basis,
-- 17 invalid OHLC, 18 unknown calendar. Pinned revision 2 corrects symbol 10.
ALTER VIEW market_read.instruments_v1 RENAME TO fixture_v03_instruments;
CREATE VIEW market_read.instruments_v1 AS
SELECT * FROM market_read.fixture_v03_instruments
UNION ALL SELECT i::bigint,'XNYS'::text,'USD'::text,NULL::date,NULL::date,1::bigint,NULL::bigint
FROM generate_series(10,18) i;
ALTER VIEW market_read.coverage_v1 RENAME TO fixture_v03_coverage;
CREATE VIEW market_read.coverage_v1 AS
SELECT * FROM market_read.fixture_v03_coverage
UNION ALL
SELECT r::bigint,i::bigint,'2025-01-06'::date,'unknown'::text,NULL::date,NULL::date,
       CASE WHEN i=15 THEN 'unrecognized_basis' ELSE 'vendor_reported_unverified' END,
       CASE WHEN i=18 THEN 'unknown' ELSE 'verified' END,
       CASE WHEN i IN (10,11) THEN '["RETROSPECTIVE","UNKNOWN_ACTION_COVERAGE","REPORTED_CORPORATE_ACTIONS"]'::jsonb
            ELSE '["RETROSPECTIVE","UNKNOWN_ACTION_COVERAGE"]'::jsonb END,'fixture'::text
FROM generate_series(1,2) r CROSS JOIN generate_series(10,18) i;
INSERT INTO market_private.bars(instrument_id,session_date,open,high,low,close,volume,price_basis,valid_from_rev,valid_to_rev,source)
SELECT i,'2025-01-02',10,11,9,10,100,
       CASE WHEN i=15 THEN 'unrecognized_basis' ELSE 'vendor_reported_unverified' END,1,NULL,'fixture'
FROM generate_series(10,18) i;
INSERT INTO market_private.bars(instrument_id,session_date,open,high,low,close,volume,price_basis,valid_from_rev,valid_to_rev,source)
SELECT i,'2025-01-03',CASE WHEN i=11 THEN 100 ELSE 11 END,
       CASE WHEN i=11 THEN 105 WHEN i=17 THEN 8 ELSE 12 END,
       CASE WHEN i=11 THEN 99 ELSE 10 END,CASE WHEN i=11 THEN 101 ELSE 12 END,
       CASE WHEN i=13 THEN 0 ELSE 100 END,
       CASE WHEN i=15 THEN 'unrecognized_basis' ELSE 'vendor_reported_unverified' END,
       1,CASE WHEN i=10 THEN 2 ELSE NULL END,'fixture'
FROM generate_series(10,18) i WHERE i<>14;
INSERT INTO market_private.bars(instrument_id,session_date,open,high,low,close,volume,price_basis,valid_from_rev,valid_to_rev,source)
VALUES (10,'2025-01-03',11,22,10,22,100,'vendor_reported_unverified',2,NULL,'fixture');
INSERT INTO market_private.bars(instrument_id,session_date,open,high,low,close,volume,price_basis,valid_from_rev,valid_to_rev,source)
SELECT i,'2025-01-06',CASE WHEN i=11 THEN 50 ELSE 13 END,
       CASE WHEN i=11 THEN 52 ELSE 13 END,CASE WHEN i=11 THEN 49 ELSE 13 END,
       CASE WHEN i=11 THEN 50 ELSE 13 END,100,
       CASE WHEN i=15 THEN 'unrecognized_basis' WHEN i=16 THEN 'raw_verified' ELSE 'vendor_reported_unverified' END,
       1,NULL,CASE WHEN i=12 THEN 'other-source' ELSE 'fixture' END
FROM generate_series(10,18) i;
ALTER VIEW market_read.corporate_actions_v1 RENAME TO fixture_v03_actions;
CREATE VIEW market_read.corporate_actions_v1 AS
SELECT * FROM market_read.fixture_v03_actions
UNION ALL SELECT i::bigint,'2025-01-06'::date,1::bigint,NULL::bigint FROM generate_series(10,11) i;

ALTER VIEW signal_read.signal_runs_v1 RENAME TO fixture_v03_runs_for_v04;
CREATE VIEW signal_read.signal_runs_v1 AS
SELECT * FROM signal_read.fixture_v03_runs_for_v04
UNION ALL SELECT ('10000000-0000-0000-0000-00000000000'||r)::uuid,
 '40000000-0000-0000-0000-000000000005'::uuid,(r-4)::bigint,'[10,11,12,13,14,15,16,17,18]'::jsonb,
 '2025-01-02'::date,'2025-01-06'::date,'{}'::jsonb,'{"basis":"mixed"}'::jsonb,'fixture-explorer-2'::text,
 'explorer-2'::text,'fixture-v04-'||r,'["RETROSPECTIVE","UNVERIFIED_PRICE_BASIS"]'::jsonb
FROM generate_series(5,6) r;
ALTER VIEW signal_read.signals_v1 RENAME TO fixture_v03_signals_for_v04;
CREATE VIEW signal_read.signals_v1 AS
SELECT * FROM signal_read.fixture_v03_signals_for_v04
UNION ALL SELECT ('10000000-0000-0000-0000-00000000000'||r)::uuid,i::bigint,d::date,
 CASE WHEN d='2025-01-02' OR (d='2025-01-06' AND i=10) THEN true
      WHEN d='2025-01-03' AND i=11 THEN NULL ELSE false END
FROM generate_series(5,6) r CROSS JOIN generate_series(10,18) i
CROSS JOIN (VALUES ('2025-01-02'),('2025-01-03'),('2025-01-06')) v(d);
ALTER VIEW signal_read.screening_runs_v1 RENAME TO fixture_v03_screen_runs_for_v04;
CREATE VIEW signal_read.screening_runs_v1 AS
SELECT * FROM signal_read.fixture_v03_screen_runs_for_v04
UNION ALL SELECT ('20000000-0000-0000-0000-00000000000'||r)::uuid,
 ('10000000-0000-0000-0000-00000000000'||r)::uuid,'2025-01-02'::date,'{"passed":9,"rejected":0,"unavailable":0}'::jsonb,
 '["UNVERIFIED_PRICE_BASIS"]'::jsonb FROM generate_series(5,6) r;
ALTER VIEW signal_read.screening_results_v1 RENAME TO fixture_v03_screen_results_for_v04;
CREATE VIEW signal_read.screening_results_v1 AS
SELECT * FROM signal_read.fixture_v03_screen_results_for_v04
UNION ALL SELECT ('20000000-0000-0000-0000-00000000000'||r)::uuid,i::bigint,'2025-01-02'::date,'passed'::text
FROM generate_series(5,6) r CROSS JOIN generate_series(10,18) i;
ALTER VIEW signal_read.condition_results_v1 RENAME TO fixture_v03_conditions_for_v04;
CREATE VIEW signal_read.condition_results_v1 AS
SELECT * FROM signal_read.fixture_v03_conditions_for_v04
UNION ALL SELECT '10000000-0000-0000-0000-000000000005'::uuid,i::bigint,'2025-01-02'::date,'entry'::text,true,NULL::float8
FROM generate_series(10,18) i;

-- Producer-shaped S3 artifacts, not a replacement for a real S3 live run.
ALTER VIEW backtest_read.runs_v1 RENAME TO fixture_v03_backtest_runs;
CREATE VIEW backtest_read.runs_v1 AS
SELECT * FROM backtest_read.fixture_v03_backtest_runs
UNION ALL SELECT ('30000000-0000-0000-0000-00000000000'||r)::uuid,
 '10000000-0000-0000-0000-000000000005'::uuid,1::bigint,'2025-01-02'::date,'2025-01-06'::date,
 CASE WHEN r=2 THEN '{"initial_cash":1000,"research_mode":"price_series"}'::jsonb ELSE '{"initial_cash":1000}'::jsonb END,
 'fixture-v04-'||r,'fixture-s3-v04'::text,
 CASE WHEN r=2 THEN 'hypothetical-price-series-1' ELSE 'hypothetical-1' END,'USD'::text,
 '["UNKNOWN_ACTION_COVERAGE","REPORTED_CORPORATE_ACTIONS"]'::jsonb FROM generate_series(2,3) r;
ALTER VIEW backtest_read.instrument_results_v1 RENAME TO fixture_v03_backtest_results;
CREATE VIEW backtest_read.instrument_results_v1 AS
SELECT * FROM backtest_read.fixture_v03_backtest_results
UNION ALL SELECT ('30000000-0000-0000-0000-00000000000'||r)::uuid,i::bigint,
 CASE WHEN r=2 AND i IN (10,11) THEN 'succeeded' ELSE 'unavailable' END,
 CASE WHEN r=2 AND i IN (10,11) THEN NULL ELSE 'MISSING_SESSION' END,1000::numeric,
 CASE WHEN r=2 AND i=10 THEN 1020 WHEN r=2 AND i=11 THEN 950 ELSE NULL END::numeric,
 CASE WHEN r=2 AND i=10 THEN 0 WHEN r=2 AND i=11 THEN 1 ELSE NULL END::bigint,
 CASE WHEN r=2 AND i=10 THEN 20 WHEN r=2 AND i=11 THEN 0 ELSE NULL END::numeric,
 CASE WHEN r=2 AND i=10 THEN 0 WHEN r=2 AND i=11 THEN -50 ELSE NULL END::numeric,
 CASE WHEN r=2 AND i=10 THEN 1 WHEN r=2 AND i=11 THEN 0 ELSE NULL END::bigint
FROM generate_series(2,3) r CROSS JOIN generate_series(10,18) i;
ALTER VIEW backtest_read.equity_v1 RENAME TO fixture_v03_backtest_equity;
CREATE VIEW backtest_read.equity_v1 AS
SELECT * FROM backtest_read.fixture_v03_backtest_equity
UNION ALL SELECT '30000000-0000-0000-0000-000000000002'::uuid,i::bigint,d::date,e::numeric,q::bigint
FROM (VALUES (10,'2025-01-02',1000,0),(10,'2025-01-03',1010,10),(10,'2025-01-06',1020,0),
             (11,'2025-01-02',1000,0),(11,'2025-01-03',1001,1),(11,'2025-01-06',950,1)) v(i,d,e,q);
ALTER VIEW backtest_read.trades_v1 RENAME TO fixture_v03_backtest_trades;
CREATE VIEW backtest_read.trades_v1 AS
SELECT * FROM backtest_read.fixture_v03_backtest_trades
UNION ALL SELECT '30000000-0000-0000-0000-000000000002'::uuid,10::bigint,'50000000-0000-0000-0000-000000000002'::uuid,20::numeric,2::bigint;
GRANT SELECT ON market_read.instruments_v1,market_read.coverage_v1,market_read.corporate_actions_v1,
 signal_read.signal_runs_v1,signal_read.signals_v1,signal_read.screening_runs_v1,signal_read.screening_results_v1,signal_read.condition_results_v1,
 backtest_read.runs_v1,backtest_read.instrument_results_v1,backtest_read.equity_v1,backtest_read.trades_v1 TO evaluation_runtime;
