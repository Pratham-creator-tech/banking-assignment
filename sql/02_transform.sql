-- 02_transform.sql : raw -> typed. Order of operations matters:
--   1. pick the latest event per txn_id from ALL events (valid or not)
--   2. validate only that latest event; never fall back to an older one
-- Temp tables vanish at COMMIT/ROLLBACK, so nothing leaks between runs.

-- accounts (typed; PK/NOT NULL violations abort the run loudly)
INSERT INTO accounts (account_id, customer_id, currency)
SELECT account_id, customer_id, currency FROM raw_accounts ORDER BY row_num;

-- ledger (typed; a malformed ledger row aborts the run: ledger is the control total, never quarantined)
INSERT INTO ledger (txn_id, account_id, txn_date, direction, amount)
SELECT txn_id, account_id, txn_date::date, direction, amount::numeric
FROM raw_ledger ORDER BY row_num;

-- Step 1: parse the key and the timestamp that decides ordering
CREATE TEMP TABLE stg_parsed ON COMMIT DROP AS
SELECT r.*,
       CASE WHEN btrim(r.txn_id) = '' THEN NULL ELSE r.txn_id END AS key_id,
       safe_ts(r.updated_at) AS ts
FROM raw_transactions r;

-- Rows that cannot take part in "latest" selection at all
INSERT INTO rejected_transactions
    (txn_id, reason, source_row_num, account_id, txn_date, direction, amount, status, updated_at)
SELECT key_id,
       CASE WHEN key_id IS NULL THEN 'missing_txn_id' ELSE 'invalid_updated_at' END,
       row_num, account_id, txn_date, direction, amount, status, updated_at
FROM stg_parsed
WHERE key_id IS NULL OR ts IS NULL
ORDER BY row_num;

-- Step 2: latest event per txn_id. Exact duplicates collapse via GROUP BY.
-- If two DIFFERENT events share the max timestamp, n_variants > 1 -> flagged as conflicting.
CREATE TEMP TABLE stg_latest ON COMMIT DROP AS
WITH cand AS (
    SELECT * FROM stg_parsed WHERE key_id IS NOT NULL AND ts IS NOT NULL
), mx AS (
    SELECT key_id, max(ts) AS ts FROM cand GROUP BY key_id
), top AS (
    SELECT c.key_id, c.account_id, c.txn_date, c.direction, c.amount, c.status, c.ts,
           min(c.row_num)                                  AS row_num,
           (array_agg(c.updated_at ORDER BY c.row_num))[1] AS updated_at
    FROM cand c JOIN mx ON mx.key_id = c.key_id AND mx.ts = c.ts
    GROUP BY c.key_id, c.account_id, c.txn_date, c.direction, c.amount, c.status, c.ts
)
SELECT t.*,
       count(*)     OVER (PARTITION BY key_id)                 AS n_variants,
       row_number() OVER (PARTITION BY key_id ORDER BY row_num) AS rn
FROM top t;

-- Step 3: validate ONLY the latest event. First failing rule wins -> one reason per row.
CREATE TEMP TABLE stg_validated ON COMMIT DROP AS
SELECT l.*,
       safe_date(l.txn_date)   AS d,
       safe_amount(l.amount)   AS amt,
       CASE
         WHEN l.n_variants > 1                                              THEN 'conflicting_events'
         WHEN NOT EXISTS (SELECT 1 FROM accounts a WHERE a.account_id = l.account_id)
                                                                            THEN 'unknown_account'
         WHEN safe_date(l.txn_date) IS NULL                                 THEN 'invalid_txn_date'
         WHEN l.direction IS NULL OR l.direction NOT IN ('CREDIT','DEBIT')  THEN 'invalid_direction'
         WHEN safe_amount(l.amount) IS NULL                                 THEN 'invalid_amount'
         WHEN l.status IS NULL OR l.status NOT IN ('SUCCESS','FAILED','PENDING') THEN 'invalid_status'
       END AS reason
FROM stg_latest l
WHERE l.rn = 1;

INSERT INTO rejected_transactions
    (txn_id, reason, source_row_num, account_id, txn_date, direction, amount, status, updated_at)
SELECT key_id, reason, row_num, account_id, txn_date, direction, amount, status, updated_at
FROM stg_validated WHERE reason IS NOT NULL
ORDER BY row_num;

INSERT INTO clean_transactions
    (txn_id, account_id, txn_date, direction, amount, status, updated_at, source_row_num)
SELECT key_id, account_id, d, direction, amt, status, ts, row_num
FROM stg_validated WHERE reason IS NULL
ORDER BY row_num;
