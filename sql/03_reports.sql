-- 03_reports.sql : reporting views. Only SUCCESS transactions are "posted".

DROP VIEW IF EXISTS daily_account_report;
DROP VIEW IF EXISTS reconciliation_exceptions;

CREATE VIEW daily_account_report AS
WITH daily AS (
    SELECT txn_date, account_id,
           COUNT(*)                                                   AS successful_txn_count,
           COALESCE(SUM(amount) FILTER (WHERE direction = 'CREDIT'), 0.00) AS credit_total,
           COALESCE(SUM(amount) FILTER (WHERE direction = 'DEBIT'),  0.00) AS debit_total
    FROM clean_transactions
    WHERE status = 'SUCCESS'
    GROUP BY txn_date, account_id          -- only days/accounts that have successful txns
)
SELECT txn_date, account_id, successful_txn_count, credit_total, debit_total,
       credit_total - debit_total AS net_movement,
       -- running sum of net movement; NOT a bank balance (no opening balance supplied)
       SUM(credit_total - debit_total) OVER (PARTITION BY account_id ORDER BY txn_date)
           AS cumulative_net_movement
FROM daily;

CREATE VIEW reconciliation_exceptions AS
WITH src AS (
    SELECT txn_id, account_id, txn_date, direction, amount
    FROM clean_transactions WHERE status = 'SUCCESS'
), j AS (
    SELECT COALESCE(s.txn_id, l.txn_id) AS txn_id,
           (s.txn_id IS NOT NULL) AS in_src, (l.txn_id IS NOT NULL) AS in_ledger,
           s.account_id AS source_account_id, l.account_id AS ledger_account_id,
           s.txn_date   AS source_txn_date,   l.txn_date   AS ledger_txn_date,
           s.direction  AS source_direction,  l.direction  AS ledger_direction,
           s.amount     AS source_amount,     l.amount     AS ledger_amount
    FROM src s FULL OUTER JOIN ledger l ON l.txn_id = s.txn_id
), d AS (
    SELECT j.*,
           CASE WHEN in_src AND in_ledger THEN
               concat_ws(',',
                   CASE WHEN source_account_id IS DISTINCT FROM ledger_account_id THEN 'account_id' END,
                   CASE WHEN source_txn_date   IS DISTINCT FROM ledger_txn_date   THEN 'txn_date'   END,
                   CASE WHEN source_direction  IS DISTINCT FROM ledger_direction  THEN 'direction'  END,
                   CASE WHEN source_amount     IS DISTINCT FROM ledger_amount     THEN 'amount'     END)
           END AS differing_fields
    FROM j
)
SELECT d.txn_id,
       CASE WHEN NOT in_ledger THEN 'MISSING_IN_LEDGER'
            WHEN NOT in_src    THEN 'LEDGER_ONLY'
            ELSE 'MISMATCH' END                         AS issue_type,
       d.differing_fields,
       d.source_account_id, d.ledger_account_id,
       d.source_txn_date,   d.ledger_txn_date,
       d.source_direction,  d.ledger_direction,
       d.source_amount,     d.ledger_amount,
       ct.status                                        AS source_status  -- context for LEDGER_ONLY (e.g. FAILED/PENDING/rejected)
FROM d
LEFT JOIN clean_transactions ct ON ct.txn_id = d.txn_id
WHERE NOT in_ledger OR NOT in_src OR d.differing_fields <> '';
