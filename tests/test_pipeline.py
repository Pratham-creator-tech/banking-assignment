from decimal import Decimal

import pytest

from scripts.run_pipeline import run


def q(conn, sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall()


def go(conn, make_inputs, tmp_path, txns, ledger=()):
    d = make_inputs(list(txns), list(ledger))
    return run(conn, d, tmp_path / "out")


# ---- 1. latest-event selection -------------------------------------------------------------
def test_latest_event_wins_regardless_of_file_order(conn, make_inputs, tmp_path):
    go(conn, make_inputs, tmp_path, [
        "T1,A1,2026-11-01,CREDIT,100.00,SUCCESS,2026-11-01T11:00:00Z",   # latest, listed first
        "T1,A1,2026-11-01,CREDIT,100.00,PENDING,2026-11-01T10:00:00Z",
        "T2,A1,2026-11-01,DEBIT,50.00,SUCCESS,2026-11-01T10:00:00Z",
        "T2,A1,2026-11-01,DEBIT,50.00,FAILED,2026-11-01T12:00:00Z",      # later FAILED supersedes SUCCESS
    ])
    assert q(conn, "SELECT txn_id, status FROM clean_transactions ORDER BY txn_id") == [
        ("T1", "SUCCESS"), ("T2", "FAILED")]
    # only T1 is posted
    assert q(conn, "SELECT account_id, successful_txn_count FROM daily_account_report") == [("A1", 1)]


# ---- 2. duplicate prevention ---------------------------------------------------------------
def test_exact_duplicates_create_one_transaction(conn, make_inputs, tmp_path):
    row = "T1,A1,2026-11-01,CREDIT,100.00,SUCCESS,2026-11-01T10:00:00Z"
    go(conn, make_inputs, tmp_path, [row, row, row])
    assert q(conn, "SELECT count(*) FROM clean_transactions") == [(1,)]
    assert q(conn, "SELECT count(*) FROM rejected_transactions") == [(0,)]
    assert q(conn, "SELECT successful_txn_count FROM daily_account_report") == [(1,)]


def test_same_timestamp_conflict_is_rejected_not_guessed(conn, make_inputs, tmp_path):
    go(conn, make_inputs, tmp_path, [
        "T1,A1,2026-11-01,CREDIT,100.00,SUCCESS,2026-11-01T10:00:00Z",
        "T1,A1,2026-11-01,CREDIT,999.00,SUCCESS,2026-11-01T10:00:00Z",
    ])
    assert q(conn, "SELECT count(*) FROM clean_transactions") == [(0,)]
    assert q(conn, "SELECT txn_id, reason FROM rejected_transactions") == [("T1", "conflicting_events")]


# ---- 3. rejected records -------------------------------------------------------------------
def test_invalid_latest_event_is_rejected_and_never_falls_back(conn, make_inputs, tmp_path):
    go(conn, make_inputs, tmp_path, [
        "T1,A1,2026-11-01,CREDIT,100.00,SUCCESS,2026-11-01T10:00:00Z",   # older, valid
        "T1,A1,2026-11-01,CREDIT,-5.00,SUCCESS,2026-11-01T11:00:00Z",    # latest, invalid
    ])
    assert q(conn, "SELECT count(*) FROM clean_transactions") == [(0,)]       # no fallback
    assert q(conn, "SELECT txn_id, reason FROM rejected_transactions") == [("T1", "invalid_amount")]
    assert q(conn, "SELECT count(*) FROM daily_account_report") == [(0,)]


@pytest.mark.parametrize("row, reason", [
    ("T1,NOPE,2026-11-01,CREDIT,10.00,SUCCESS,2026-11-01T10:00:00Z",  "unknown_account"),
    ("T1,A1,2026-02-30,CREDIT,10.00,SUCCESS,2026-11-01T10:00:00Z",    "invalid_txn_date"),
    ("T1,A1,01/11/2026,CREDIT,10.00,SUCCESS,2026-11-01T10:00:00Z",    "invalid_txn_date"),
    ("T1,A1,2026-11-01,credit,10.00,SUCCESS,2026-11-01T10:00:00Z",    "invalid_direction"),
    ("T1,A1,2026-11-01,CREDIT,10.005,SUCCESS,2026-11-01T10:00:00Z",   "invalid_amount"),
    ("T1,A1,2026-11-01,CREDIT,0.00,SUCCESS,2026-11-01T10:00:00Z",     "invalid_amount"),
    ("T1,A1,2026-11-01,CREDIT,abc,SUCCESS,2026-11-01T10:00:00Z",      "invalid_amount"),
    ("T1,A1,2026-11-01,CREDIT,10.00,DONE,2026-11-01T10:00:00Z",       "invalid_status"),
    ("T1,A1,2026-11-01,CREDIT,10.00,SUCCESS,not-a-time",              "invalid_updated_at"),
    (",A1,2026-11-01,CREDIT,10.00,SUCCESS,2026-11-01T10:00:00Z",      "missing_txn_id"),
])
def test_each_validation_rule_gives_its_reason(conn, make_inputs, tmp_path, row, reason):
    go(conn, make_inputs, tmp_path, [row])
    rows = q(conn, "SELECT reason FROM rejected_transactions")
    assert rows == [(reason,)]
    assert q(conn, "SELECT count(*) FROM clean_transactions") == [(0,)]


def test_failed_and_pending_are_valid_but_not_reported(conn, make_inputs, tmp_path):
    go(conn, make_inputs, tmp_path, [
        "T1,A1,2026-11-01,CREDIT,10.00,FAILED,2026-11-01T10:00:00Z",
        "T2,A1,2026-11-01,CREDIT,10.00,PENDING,2026-11-01T10:00:00Z",
    ])
    assert q(conn, "SELECT count(*) FROM clean_transactions") == [(2,)]
    assert q(conn, "SELECT count(*) FROM rejected_transactions") == [(0,)]
    assert q(conn, "SELECT count(*) FROM daily_account_report") == [(0,)]


# ---- daily report --------------------------------------------------------------------------
def test_daily_report_totals_and_cumulative(conn, make_inputs, tmp_path):
    go(conn, make_inputs, tmp_path, [
        "T1,A1,2026-11-01,CREDIT,100.50,SUCCESS,2026-11-01T10:00:00Z",
        "T2,A1,2026-11-01,DEBIT,30.25,SUCCESS,2026-11-01T10:00:00Z",
        "T3,A1,2026-11-03,DEBIT,10.00,SUCCESS,2026-11-03T10:00:00Z",   # gap day 11-02 -> no row
        "T4,A2,2026-11-01,CREDIT,5.00,SUCCESS,2026-11-01T10:00:00Z",
    ])
    from decimal import Decimal as D
    rows = q(conn, """SELECT account_id, txn_date::text, successful_txn_count, credit_total, debit_total,
                             net_movement, cumulative_net_movement
                      FROM daily_account_report ORDER BY account_id, txn_date""")
    assert rows == [
        ("A1", "2026-11-01", 2, D("100.50"), D("30.25"), D("70.25"), D("70.25")),
        ("A1", "2026-11-03", 1, D("0.00"),   D("10.00"), D("-10.00"), D("60.25")),
        ("A2", "2026-11-01", 1, D("5.00"),   D("0.00"),  D("5.00"),  D("5.00")),
    ]


# ---- 4. reconciliation ---------------------------------------------------------------------
def test_reconciliation_all_issue_types(conn, make_inputs, tmp_path):
    go(conn, make_inputs, tmp_path,
       txns=[
           "OK,A1,2026-11-01,CREDIT,10.00,SUCCESS,2026-11-01T10:00:00Z",      # matches
           "MISS,A1,2026-11-01,CREDIT,20.00,SUCCESS,2026-11-01T10:00:00Z",    # not in ledger
           "MULTI,A1,2026-11-01,CREDIT,30.00,SUCCESS,2026-11-01T10:00:00Z",   # 4 fields differ
           "FAILSRC,A1,2026-11-01,CREDIT,40.00,FAILED,2026-11-01T10:00:00Z",  # not posted at source
           "DEC,A1,2026-11-01,CREDIT,50.00,SUCCESS,2026-11-01T10:00:00Z",     # same value, other scale
       ],
       ledger=[
           "OK,A1,2026-11-01,CREDIT,10.00",
           "MULTI,A2,2026-11-02,DEBIT,31.00",
           "FAILSRC,A1,2026-11-01,CREDIT,40.00",
           "ONLYL,A3,2026-11-01,CREDIT,60.00",
           "DEC,A1,2026-11-01,CREDIT,50.0",
       ])
    rows = q(conn, "SELECT txn_id, issue_type, differing_fields FROM reconciliation_exceptions ORDER BY txn_id")
    assert rows == [
        ("FAILSRC", "LEDGER_ONLY", None),
        ("MISS",    "MISSING_IN_LEDGER", None),
        ("MULTI",   "MISMATCH", "account_id,txn_date,direction,amount"),   # ONE row, all fields listed
        ("ONLYL",   "LEDGER_ONLY", None),
    ]
    # source and ledger values are both present for the mismatch; nothing was "corrected"
    row = q(conn, """SELECT source_amount, ledger_amount, source_account_id, ledger_account_id
                     FROM reconciliation_exceptions WHERE txn_id='MULTI'""")
    from decimal import Decimal as D
    assert row == [(D("30.00"), D("31.00"), "A1", "A2")]


def test_ledger_amount_is_not_rounded(conn, make_inputs, tmp_path):
    go(conn, make_inputs, tmp_path,
       ["T1,A1,2026-11-01,CREDIT,10.00,SUCCESS,2026-11-01T10:00:00Z"],
       ["T1,A1,2026-11-01,CREDIT,10.004"])
    assert q(conn, "SELECT differing_fields FROM reconciliation_exceptions") == [("amount",)]


# ---- 5. repeat runs & recovery -------------------------------------------------------------
def test_running_twice_gives_identical_results(conn, make_inputs, tmp_path):
    d = make_inputs(
        ["T1,A1,2026-11-01,CREDIT,10.00,PENDING,2026-11-01T09:00:00Z",
         "T1,A1,2026-11-01,CREDIT,10.00,SUCCESS,2026-11-01T10:00:00Z",
         "T1,A1,2026-11-01,CREDIT,10.00,SUCCESS,2026-11-01T10:00:00Z",
         "T2,A1,2026-11-01,CREDIT,-1.00,SUCCESS,2026-11-01T10:00:00Z"],
        ["T9,A2,2026-11-01,DEBIT,1.00"])
    c1 = run(conn, d, tmp_path / "out")
    files1 = {p.name: p.read_bytes() for p in (tmp_path / "out").glob("*.csv")}
    c2 = run(conn, d, tmp_path / "out")
    files2 = {p.name: p.read_bytes() for p in (tmp_path / "out").glob("*.csv")}
    assert c1 == c2                      # same row counts in every table / export
    assert files1 == files2              # byte-identical CSVs
    assert set(files1) == {"daily_account_report.csv", "reconciliation_exceptions.csv",
                           "rejected_transactions.csv"}
    assert c1["clean_transactions"] == 1 and c1["rejected_transactions"] == 1


def test_failed_run_rolls_back_and_keeps_previous_good_state(conn, make_inputs, tmp_path):
    good = make_inputs(["T1,A1,2026-11-01,CREDIT,10.00,SUCCESS,2026-11-01T10:00:00Z"], [])
    run(conn, good, tmp_path / "out")
    before = (tmp_path / "out" / "daily_account_report.csv").read_bytes()

    bad = make_inputs(["T1,A1,2026-11-01,CREDIT,99.00,SUCCESS,2026-11-01T10:00:00Z"],
                      ["T1,A1,not-a-date,CREDIT,99.00"])       # malformed ledger row -> run must fail
    with pytest.raises(Exception):
        run(conn, bad, tmp_path / "out")

    assert q(conn, "SELECT amount FROM clean_transactions") == [(Decimal("10.00"),)]
    assert (tmp_path / "out" / "daily_account_report.csv").read_bytes() == before   # no partial export
