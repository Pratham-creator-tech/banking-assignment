# Banking data engineering exercise

## Context

The reporting team receives transaction events from a banking application and a daily extract from the ledger. Before publishing daily reports, the team needs a repeatable way to clean the events, compare them with the ledger and identify differences.

**Deadline:** 24 hours from receipt. Aim to spend 4–6 hours. Use your own machine; no cloud account or paid services are needed. Submit what you have if time runs out, with any limitations noted.

## Inputs

All files in `data/` are synthetic. Do not modify them. See `data/README.md` for the schema and rules.

Use PostgreSQL and Python (standard library or packages of your choice). Docker Compose is supplied for PostgreSQL; a local PostgreSQL installation is equally acceptable. No Spark, dashboard, API or frontend is required.

## Tasks

1. Load the three CSV files into PostgreSQL. Keep raw data available for troubleshooting. Create typed tables for clean transactions and accounts, with appropriate keys and constraints.
2. Keep the latest event per transaction ID using `updated_at`. Identical copies should not create additional transactions. Validate the latest version against the rules in the data dictionary. Record rejected rows with a reason. Do not fall back to an older event if the latest is invalid.
3. Build a daily account report containing transaction date, account ID, successful transaction count, credit total, debit total and net movement (credits minus debits). Include only days/accounts with successful transactions. Also provide a cumulative net movement per account ordered by date (not an opening or closing bank balance).
4. Compare successful clean transactions with the ledger by transaction ID. Produce an exception report containing transaction ID, issue type, source and ledger values. Detect missing ledger records, ledger-only records and differences in account, date, direction or amount. An ID with multiple differences should have one exception row listing all differing fields. Do not silently correct either source.
5. Make the pipeline safe to run twice on the same inputs without changing results or duplicating rows. Explain how you would recover from a failed run. A transactional full refresh is acceptable; incremental loading is not required.

## Deliverables

- Source code, SQL schema and reporting queries.
- A README with setup and one command (or a short sequence of commands) to run the pipeline from a clean database.
- CSV exports: `daily_account_report.csv`, `reconciliation_exceptions.csv`, `rejected_transactions.csv`.
- A few automated checks covering latest-event selection, duplicate prevention, rejected records, reconciliation and repeat runs.
- A short note on indexing, handling larger files and protecting banking data in production. Keep it practical; no production infrastructure is required.

## Submission

Send a link to your own private repository (grant the interviewer read access), or a ZIP of your work. Do not submit database credentials or real customer data. Documentation and AI tools are permitted; disclose substantial assistance briefly and be prepared to explain and modify your solution during review.

## Review criteria

SQL and reporting correctness, data validation and reconciliation, database design, repeatability and recovery, tests and clarity. A simple working solution is preferred to an elaborate architecture. We will run your submission against the supplied files and may change a few input records to check that the logic is not hard-coded.
