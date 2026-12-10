import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

TEST_URL = os.environ.get("DATABASE_URL", "postgresql://assessment:local_assessment_only@127.0.0.1:5432/banking")


@pytest.fixture
def conn():
    """Fresh, empty schema per test (= 'clean database'); dropped afterwards.
    Using a private schema means tests never touch the real pipeline tables."""
    schema = "t_" + uuid.uuid4().hex[:8]
    try:
        admin = psycopg.connect(TEST_URL, autocommit=True, client_encoding="utf8")
    except psycopg.OperationalError as e:
        pytest.skip(f"PostgreSQL not reachable: {e}")
    admin.execute(f"CREATE SCHEMA {schema}")
    c = psycopg.connect(TEST_URL, client_encoding="utf8", options=f"-c search_path={schema}")
    yield c
    c.close()
    admin.execute(f"DROP SCHEMA {schema} CASCADE")
    admin.close()


HDR_ACC = "account_id,customer_id,currency"
HDR_TXN = "txn_id,account_id,txn_date,direction,amount,status,updated_at"
HDR_LED = "txn_id,account_id,txn_date,direction,amount"


@pytest.fixture
def make_inputs(tmp_path):
    """make_inputs(txns=[...], ledger=[...]) writes the 3 CSVs; rows are plain CSV strings."""
    def _make(txns, ledger, accounts=("A1", "A2", "A3")):
        d = tmp_path / "data"
        d.mkdir(exist_ok=True)
        (d / "accounts.csv").write_text(
            "\n".join([HDR_ACC] + [f"{a},C_{a},INR" for a in accounts]) + "\n")
        (d / "transactions.csv").write_text("\n".join([HDR_TXN] + txns) + "\n")
        (d / "ledger.csv").write_text("\n".join([HDR_LED] + ledger) + "\n")
        return d
    return _make
