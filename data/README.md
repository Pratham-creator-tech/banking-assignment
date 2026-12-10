# Input data

All amounts are INR, with two decimal places. Use an exact decimal type, not floating point. Dates are business dates; event timestamps are UTC.

| File | Columns | Notes |
|---|---|---|
| accounts.csv | account_id, customer_id, currency | One row per account; account_id is unique. |
| transactions.csv | txn_id, account_id, txn_date, direction, amount, status, updated_at | Raw event history; order is not meaningful. |
| ledger.csv | txn_id, account_id, txn_date, direction, amount | Independent posted-transaction extract; unique txn_id. |

## Rules

- Latest event means greatest `updated_at` per `txn_id`. Exact duplicate events may be collapsed. Supplied data has no conflicting events at the same timestamp; explain how you would handle them in production.
- Valid events have nonempty IDs, an account present in accounts.csv, a valid ISO date and UTC timestamp, direction CREDIT or DEBIT, positive decimal amount with at most two fractional digits, and status SUCCESS, FAILED or PENDING.
- Invalid latest events go into the rejected output with txn_id and reason. Failed and pending events are valid but are not posted and do not appear in the daily report or source side of reconciliation.
- Ledger is a posted-only extract. Reconcile all dates in the supplied files. Compare exact amounts, account, business date and direction. Missing on either side is an exception.
- Do not treat cumulative net movement as account balance: opening balances are not supplied.

The files intentionally include duplicate events, status updates, invalid records and ledger discrepancies. No external data is needed.
