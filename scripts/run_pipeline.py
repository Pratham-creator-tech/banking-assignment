#!/usr/bin/env python3
"""Banking reconciliation pipeline: load -> clean -> report -> reconcile -> export.

Everything database-side happens in ONE transaction (transactional full refresh):
  * failure  -> automatic rollback, previous good tables remain untouched
  * re-run   -> TRUNCATE + reload gives identical results, no duplicates
CSV files are written only after a successful COMMIT.
"""
import argparse
import csv
import os
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "sql"
DEFAULT_URL = "postgresql://assessment:local_assessment_only@127.0.0.1:5432/banking"   # local dev default; override with DATABASE_URL

# raw table -> (csv file, expected header)
SOURCES = {
    "raw_accounts":     ("accounts.csv",     ["account_id", "customer_id", "currency"]),
    "raw_transactions": ("transactions.csv", ["txn_id", "account_id", "txn_date", "direction",
                                              "amount", "status", "updated_at"]),
    "raw_ledger":       ("ledger.csv",       ["txn_id", "account_id", "txn_date", "direction", "amount"]),
}

# Explicit ORDER BY => byte-identical CSVs on every run
EXPORTS = {
    "daily_account_report.csv":
        "SELECT * FROM daily_account_report ORDER BY account_id, txn_date",
    "reconciliation_exceptions.csv":
        "SELECT * FROM reconciliation_exceptions ORDER BY txn_id",
    "rejected_transactions.csv":
        "SELECT txn_id, reason, source_row_num, account_id, txn_date, direction, amount, status, updated_at "
        "FROM rejected_transactions ORDER BY source_row_num",
}

TABLES = ["raw_accounts", "raw_transactions", "raw_ledger", "accounts",
          "clean_transactions", "ledger", "rejected_transactions"]


def read_sql(name):
    return (SQL_DIR / name).read_text(encoding="utf-8")


def load_csv(cur, table, path, expected_header):
    """Stream a CSV into a raw (all-TEXT) table with COPY. Header is validated, not trusted."""
    with open(path, "rb") as f:
        header_line = f.readline().decode("utf-8-sig")
        header = next(csv.reader([header_line]), [])
        if header != expected_header:
            raise ValueError(f"{path.name}: header {header} != expected {expected_header}")
        cols = ", ".join(expected_header)
        with cur.copy(f"COPY {table} ({cols}) FROM STDIN WITH (FORMAT csv)") as copy:
            while chunk := f.read(1 << 16):
                copy.write(chunk)


def fmt(v):
    return "" if v is None else str(v)


def run(conn, data_dir, output_dir):
    """Run the full refresh on an open connection. Returns summary counts. Raises on failure."""
    data_dir, output_dir = Path(data_dir), Path(output_dir)
    results = {}
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(727001)")     # one pipeline run at a time
            cur.execute(read_sql("01_schema.sql"))
            cur.execute("TRUNCATE " + ", ".join(TABLES) + " RESTART IDENTITY")
            for table, (fname, header) in SOURCES.items():
                load_csv(cur, table, data_dir / fname, header)
            cur.execute(read_sql("02_transform.sql"))
            cur.execute(read_sql("03_reports.sql"))
            for fname, query in EXPORTS.items():
                cur.execute(query)
                results[fname] = ([d.name for d in cur.description], cur.fetchall())
            counts = {}
            for t in TABLES:
                cur.execute(f"SELECT count(*) FROM {t}")
                counts[t] = cur.fetchone()[0]
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    # Only reached after COMMIT. Write to temp file then atomic rename.
    output_dir.mkdir(parents=True, exist_ok=True)
    for fname, (cols, rows) in results.items():
        tmp = output_dir / (fname + ".tmp")
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(cols)
            w.writerows([[fmt(v) for v in r] for r in rows])
        os.replace(tmp, output_dir / fname)
    counts.update({f"export:{k}": len(v[1]) for k, v in results.items()})
    return counts


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-dir", default=str(ROOT / "data"))
    p.add_argument("--output-dir", default=str(ROOT / "output"))
    p.add_argument("--database-url", default=os.environ.get("DATABASE_URL", DEFAULT_URL))
    args = p.parse_args()
    try:
        with psycopg.connect(args.database_url, client_encoding="utf8") as conn:
            counts = run(conn, args.data_dir, args.output_dir)
    except Exception as e:
        print(f"PIPELINE FAILED (rolled back, previous data intact): {e}", file=sys.stderr)
        sys.exit(1)
    for k, v in counts.items():
        print(f"{k:45s}{v:>8}")
    print(f"\nCSV exports written to {args.output_dir}")


if __name__ == "__main__":
    main()
