-- Additive producer-shaped fixture variants, on the disposable S4 cluster only.
-- Original v0.2 views/rows remain available. Revision 2 corrects the first label bar.
ALTER VIEW signal_read.signal_runs_v1 RENAME TO fixture_v02_signal_runs;
CREATE VIEW signal_read.signal_runs_v1 AS
SELECT * FROM signal_read.fixture_v02_signal_runs
UNION ALL
SELECT ('10000000-0000-0000-0000-00000000000'||r)::uuid,
       ('40000000-0000-0000-0000-00000000000'||r)::uuid,
       (r-1)::bigint, '[1,2,3]'::jsonb, '2025-01-02'::date, '2025-01-06'::date,
       '{}'::jsonb, '{"basis":"raw_verified"}'::jsonb, 'fixture-explorer-2'::text,
       'explorer-2'::text, 'fixture-explorer-2-'||r, '["RETROSPECTIVE_DATA"]'::jsonb
FROM generate_series(2,3) r;
ALTER VIEW signal_read.signals_v1 RENAME TO fixture_v02_signals;
CREATE VIEW signal_read.signals_v1 AS
SELECT * FROM signal_read.fixture_v02_signals
UNION ALL
SELECT ('10000000-0000-0000-0000-00000000000'||r)::uuid,
       instrument_id,session_date,entry_signal
FROM signal_read.fixture_v02_signals CROSS JOIN generate_series(2,3) r;
ALTER VIEW signal_read.screening_runs_v1 RENAME TO fixture_v02_screening_runs;
CREATE VIEW signal_read.screening_runs_v1 AS
SELECT * FROM signal_read.fixture_v02_screening_runs
UNION ALL
SELECT '20000000-0000-0000-0000-000000000002'::uuid,
       '10000000-0000-0000-0000-000000000002'::uuid,as_of,counts,
       '["RETROSPECTIVE_DATA","UNVERIFIED_PRICE_BASIS"]'::jsonb
FROM signal_read.fixture_v02_screening_runs;
ALTER VIEW signal_read.screening_results_v1 RENAME TO fixture_v02_screening_results;
CREATE VIEW signal_read.screening_results_v1 AS
SELECT * FROM signal_read.fixture_v02_screening_results
UNION ALL
SELECT '20000000-0000-0000-0000-000000000002'::uuid,instrument_id,as_of,status
FROM signal_read.fixture_v02_screening_results;
GRANT SELECT ON signal_read.signal_runs_v1,signal_read.signals_v1,
 signal_read.screening_runs_v1,signal_read.screening_results_v1 TO evaluation_runtime;

-- Additional symbols: known action, unknown action coverage, unsupported basis,
-- expected-bar gap, zero-volume entry, unknown calendar. Existing rows unchanged.
ALTER VIEW market_read.instruments_v1 RENAME TO fixture_v02_instruments;
CREATE VIEW market_read.instruments_v1 AS
SELECT * FROM market_read.fixture_v02_instruments
UNION ALL
SELECT i::bigint,'XNYS'::text,'USD'::text,NULL::date,NULL::date,1::bigint,NULL::bigint
FROM generate_series(4,9) i;
ALTER VIEW market_read.coverage_v1 RENAME TO fixture_v02_coverage;
CREATE VIEW market_read.coverage_v1 AS
SELECT * FROM market_read.fixture_v02_coverage
UNION ALL
SELECT r::bigint,i::bigint,'2025-01-06'::date,
       CASE WHEN i=5 THEN 'unknown' ELSE 'verified' END,
       CASE WHEN i=5 THEN NULL ELSE '2025-01-02'::date END,
       CASE WHEN i=5 THEN NULL ELSE '2025-01-06'::date END,
       CASE WHEN i=6 THEN 'vendor_reported_unverified' ELSE 'raw_verified' END,
       CASE WHEN i=9 THEN 'unknown' ELSE 'verified' END,'[]'::jsonb,'fixture'::text
FROM generate_series(1,2) r CROSS JOIN generate_series(4,9) i;
INSERT INTO market_private.bars(instrument_id,session_date,open,high,low,close,volume,price_basis,valid_from_rev,valid_to_rev)
SELECT i,'2025-01-03',10,12,9,11,CASE WHEN i=8 THEN 0 ELSE 100 END,
       CASE WHEN i=6 THEN 'vendor_reported_unverified' ELSE 'raw_verified' END,1,NULL
FROM generate_series(4,9) i WHERE i<>7;
INSERT INTO market_private.bars(instrument_id,session_date,open,high,low,close,volume,price_basis,valid_from_rev,valid_to_rev)
SELECT i,'2025-01-06',11,13,10,12,100,
       CASE WHEN i=6 THEN 'vendor_reported_unverified' ELSE 'raw_verified' END,1,NULL
FROM generate_series(4,9) i;
CREATE OR REPLACE VIEW market_read.corporate_actions_v1 AS
SELECT 4::bigint instrument_id,'2025-01-03'::date ex_date,1::bigint valid_from_rev,NULL::bigint valid_to_rev;
-- Second explorer-2 strategy uses the wider population without changing the old run.
ALTER VIEW signal_read.signal_runs_v1 RENAME TO fixture_v03_replay_runs;
CREATE VIEW signal_read.signal_runs_v1 AS
SELECT * FROM signal_read.fixture_v03_replay_runs
UNION ALL
SELECT '10000000-0000-0000-0000-000000000004'::uuid,'40000000-0000-0000-0000-000000000004'::uuid,
       1::bigint,'[1,2,3,4,5,6,7,8,9]'::jsonb,'2025-01-02'::date,'2025-01-06'::date,
       '{}'::jsonb,'{"basis":"mixed"}'::jsonb,'fixture-explorer-2','explorer-2','fixture-wide',
       '["RETROSPECTIVE_DATA","UNVERIFIED_PRICE_BASIS"]'::jsonb;
ALTER VIEW signal_read.signals_v1 RENAME TO fixture_v03_replay_signals;
CREATE VIEW signal_read.signals_v1 AS
SELECT * FROM signal_read.fixture_v03_replay_signals
UNION ALL
SELECT '10000000-0000-0000-0000-000000000004'::uuid,instrument_id,session_date,entry_signal
FROM signal_read.fixture_v02_signals
UNION ALL
SELECT '10000000-0000-0000-0000-000000000004'::uuid,i::bigint,d::date,d='2025-01-02'
FROM generate_series(4,9) i CROSS JOIN (VALUES ('2025-01-02'),('2025-01-03'),('2025-01-06')) v(d);
ALTER VIEW signal_read.screening_runs_v1 RENAME TO fixture_v03_replay_screening_runs;
CREATE VIEW signal_read.screening_runs_v1 AS
SELECT * FROM signal_read.fixture_v03_replay_screening_runs
UNION ALL
SELECT '20000000-0000-0000-0000-000000000004'::uuid,'10000000-0000-0000-0000-000000000004'::uuid,
       '2025-01-02'::date,'{"passed":7,"rejected":1,"unavailable":1}'::jsonb,'["UNVERIFIED_PRICE_BASIS"]'::jsonb;
ALTER VIEW signal_read.screening_results_v1 RENAME TO fixture_v03_replay_screening_results;
CREATE VIEW signal_read.screening_results_v1 AS
SELECT * FROM signal_read.fixture_v03_replay_screening_results
UNION ALL
SELECT '20000000-0000-0000-0000-000000000004'::uuid,instrument_id,as_of,status FROM signal_read.fixture_v02_screening_results
UNION ALL
SELECT '20000000-0000-0000-0000-000000000004'::uuid,i::bigint,'2025-01-02'::date,'passed'::text FROM generate_series(4,9) i;
GRANT SELECT ON market_read.instruments_v1,market_read.coverage_v1,signal_read.signal_runs_v1,
 signal_read.signals_v1,signal_read.screening_runs_v1,signal_read.screening_results_v1 TO evaluation_runtime;
