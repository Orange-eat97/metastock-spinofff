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
GRANT USAGE ON SCHEMA market_read TO signal_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA market_read TO signal_runtime;
