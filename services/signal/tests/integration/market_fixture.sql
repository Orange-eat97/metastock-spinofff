-- Dedicated disposable test DB only. Admin creates market fixtures, not production migration.
CREATE SCHEMA market_read;
CREATE TABLE market_read.published_datasets_v1 (revision bigint PRIMARY KEY,published_at timestamptz NOT NULL,quality_status text NOT NULL);
CREATE TABLE market_read.instruments_v1 (instrument_id bigint,exchange text,listed_on date,delisted_on date,currency text,instrument_type text,valid_from_rev bigint,valid_to_rev bigint);
CREATE TABLE market_read.coverage_v1 (revision bigint,instrument_id bigint,start_date date,end_date date,price_basis text,calendar_status text,warnings jsonb,action_coverage text,source text);
CREATE TABLE market_read.sessions_v1 (exchange text,session_date date,close_at timestamptz,valid_from_rev bigint,valid_to_rev bigint);
CREATE TABLE market_read.daily_ohlcv_v1 (instrument_id bigint,session_date date,open numeric(38,12),high numeric(38,12),low numeric(38,12),close numeric(38,12),volume bigint,price_basis text,valid_from_rev bigint,valid_to_rev bigint);
INSERT INTO market_read.published_datasets_v1 VALUES (1,'2025-01-04T00:00Z','clean'),(2,'2025-01-05T00:00Z','clean');
INSERT INTO market_read.instruments_v1 SELECT i,'XNYS','2025-01-02',NULL,'USD','equity',1,NULL FROM generate_series(1,3) i;
INSERT INTO market_read.coverage_v1 SELECT r,i,'2025-01-02','2025-01-03','raw_verified','verified','[]','verified','fixture' FROM generate_series(1,2) r CROSS JOIN generate_series(1,3) i;
INSERT INTO market_read.sessions_v1 VALUES ('XNYS','2025-01-02','2025-01-02T21:00Z',1,NULL),('XNYS','2025-01-03','2025-01-03T21:00Z',1,NULL);
INSERT INTO market_read.daily_ohlcv_v1 VALUES
(1,'2025-01-02',10,10,10,10,100,'raw_verified',1,NULL),
(1,'2025-01-03',12,12,12,12,100,'raw_verified',1,2),
(1,'2025-01-03',8,8,8,8,100,'raw_verified',2,NULL),
(2,'2025-01-02',10,10,10,10,100,'raw_verified',1,NULL),
(2,'2025-01-03',9,9,9,9,100,'raw_verified',1,NULL),
(3,'2025-01-02',10,10,10,10,100,'raw_verified',1,NULL);
-- Production v1 bars have an explicit source, which must match coverage.
-- Preserve every legacy fixture bar, date, revision and numerical oracle.
ALTER TABLE market_read.daily_ohlcv_v1 ADD COLUMN source text NOT NULL DEFAULT 'fixture';

-- Additional synthetic symbols and independent revisions for v0.4 only.
-- Never modify the original symbols/revisions. Revision 4 corrects only symbol 11.
INSERT INTO market_read.published_datasets_v1 VALUES
    (3,'2025-01-10T00:00Z','clean'),(4,'2025-01-11T00:00Z','clean'),
    (5,'2025-01-12T00:00Z','clean');
INSERT INTO market_read.instruments_v1 VALUES
    (11,'XNYS','2025-01-06',NULL,'USD','equity',3,NULL),
    (12,'XNAS','2025-01-06',NULL,'USD','equity',3,NULL),
    (13,'XNAS','2025-01-06',NULL,'USD','equity',3,NULL),
    (14,'XNYS','2025-01-06',NULL,'USD','equity',5,NULL),
    (15,'XNAS','2025-01-06',NULL,'USD','equity',5,NULL);
INSERT INTO market_read.sessions_v1
    SELECT e,d::date,(d::date+time '21:00') AT TIME ZONE 'UTC',3,NULL
    FROM (VALUES ('XNYS'),('XNAS')) exchanges(e)
    CROSS JOIN generate_series('2025-01-06'::date,'2025-01-09'::date,interval '1 day') d;
INSERT INTO market_read.coverage_v1
    SELECT r,i,'2025-01-06','2025-01-09','vendor_reported_unverified','verified',
        CASE WHEN i=11 THEN '["UNKNOWN_ACTION_COVERAGE","RETROSPECTIVE","REPORTED_CORPORATE_ACTIONS","PROVISIONAL_TICKER_IDENTITY"]'::jsonb
             WHEN i=13 THEN '["UNKNOWN_ACTION_COVERAGE","RETROSPECTIVE","MISSING_SESSIONS"]'::jsonb
             ELSE '["UNKNOWN_ACTION_COVERAGE","RETROSPECTIVE"]'::jsonb END,
        'unknown','yahoo' FROM generate_series(3,4) r CROSS JOIN generate_series(11,13) i;
INSERT INTO market_read.coverage_v1 VALUES
    (5,14,'2025-01-06','2025-01-09','vendor_reported_unverified','verified','[]','unknown','yahoo'),
    (5,15,'2025-01-06','2025-01-09','vendor_reported_unverified','verified','[]','unknown','yahoo');
INSERT INTO market_read.daily_ohlcv_v1
    (instrument_id,session_date,open,high,low,close,volume,price_basis,valid_from_rev,valid_to_rev,source)
    SELECT i,d,p,p,p,p,v,'vendor_reported_unverified',3,vt,'yahoo' FROM (VALUES
        (11,'2025-01-06'::date,100,100,NULL::bigint), (11,'2025-01-07',50,100,NULL),
        (11,'2025-01-08',51,0,NULL), (11,'2025-01-09',52,100,4),
        (12,'2025-01-06',30,100,NULL), (12,'2025-01-07',29,100,NULL),
        (12,'2025-01-08',28,100,NULL), (12,'2025-01-09',27,100,NULL),
        (13,'2025-01-06',70,100,NULL), (13,'2025-01-07',71,100,NULL),
        (13,'2025-01-09',72,100,NULL)) AS bars(i,d,p,v,vt);
INSERT INTO market_read.daily_ohlcv_v1
    (instrument_id,session_date,open,high,low,close,volume,price_basis,valid_from_rev,valid_to_rev,source)
    VALUES (11,'2025-01-09',49,49,49,49,100,'vendor_reported_unverified',4,NULL,'yahoo'),
           (14,'2025-01-06',10,10,10,10,100,'vendor_reported_unverified',5,NULL,'fixture'),
           (15,'2025-01-06',10,10,10,10,100,'raw_verified',5,NULL,'yahoo');
GRANT USAGE ON SCHEMA market_read TO signal_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA market_read TO signal_runtime;
