-- 01_schema.sql : helper functions, raw tables, typed tables.
-- Safe to run repeatedly (IF NOT EXISTS / OR REPLACE); the pipeline runs it inside its transaction.

-- ---------------------------------------------------------------------------
-- Safe casts: return NULL instead of raising, so one bad value never kills the load.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION safe_date(p TEXT) RETURNS DATE
LANGUAGE plpgsql STABLE AS $$
BEGIN
    IF p !~ '^\d{4}-\d{2}-\d{2}$' THEN RETURN NULL; END IF;   -- strict ISO yyyy-mm-dd
    RETURN p::date;                                            -- rejects 2026-02-30 etc.
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION safe_ts(p TEXT) RETURNS TIMESTAMPTZ
LANGUAGE plpgsql STABLE AS $$
BEGIN
    -- ISO-8601 UTC only: ...Z or ...+00:00, optional fractional seconds
    IF p !~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|\+00:00)$' THEN RETURN NULL; END IF;
    RETURN p::timestamptz;
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION safe_amount(p TEXT) RETURNS NUMERIC(18,2)
LANGUAGE plpgsql STABLE AS $$
DECLARE v NUMERIC(18,2);
BEGIN
    IF p !~ '^\d{1,16}(\.\d{1,2})?$' THEN RETURN NULL; END IF; -- unsigned, max 2 decimals
    v := p::numeric(18,2);
    IF v <= 0 THEN RETURN NULL; END IF;                        -- must be positive
    RETURN v;
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;

-- ---------------------------------------------------------------------------
-- RAW layer: everything TEXT, exactly as in the file. row_num = line order in the file.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw_accounts (
    row_num     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id  TEXT, customer_id TEXT, currency TEXT
);
CREATE TABLE IF NOT EXISTS raw_transactions (
    row_num     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    txn_id TEXT, account_id TEXT, txn_date TEXT, direction TEXT,
    amount TEXT, status TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS raw_ledger (
    row_num     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    txn_id TEXT, account_id TEXT, txn_date TEXT, direction TEXT, amount TEXT
);

-- ---------------------------------------------------------------------------
-- TYPED layer
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS accounts (
    account_id   TEXT PRIMARY KEY,
    customer_id  TEXT NOT NULL,
    currency     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clean_transactions (
    txn_id         TEXT PRIMARY KEY,
    account_id     TEXT          NOT NULL REFERENCES accounts(account_id),
    txn_date       DATE          NOT NULL,
    direction      TEXT          NOT NULL CHECK (direction IN ('CREDIT','DEBIT')),
    amount         NUMERIC(18,2) NOT NULL CHECK (amount > 0),
    status         TEXT          NOT NULL CHECK (status IN ('SUCCESS','FAILED','PENDING')),
    updated_at     TIMESTAMPTZ   NOT NULL,
    source_row_num BIGINT        NOT NULL           -- traceability back to raw_transactions
);
-- serves the daily report (SUCCESS only, grouped by account/date)
CREATE INDEX IF NOT EXISTS ix_clean_success_acct_date
    ON clean_transactions (account_id, txn_date) WHERE status = 'SUCCESS';

-- Ledger is an external extract: amount kept as unconstrained NUMERIC so nothing is rounded
-- silently, and no CHECK/FK so a discrepancy becomes a reported exception, not a failed load.
CREATE TABLE IF NOT EXISTS ledger (
    txn_id      TEXT PRIMARY KEY,
    account_id  TEXT    NOT NULL,
    txn_date    DATE    NOT NULL,
    direction   TEXT    NOT NULL,
    amount      NUMERIC NOT NULL
);

CREATE TABLE IF NOT EXISTS rejected_transactions (
    reject_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    txn_id          TEXT,                 -- NULL when the ID itself is missing
    reason          TEXT NOT NULL,
    source_row_num  BIGINT NOT NULL,
    account_id TEXT, txn_date TEXT, direction TEXT, amount TEXT, status TEXT, updated_at TEXT  -- raw values
);
