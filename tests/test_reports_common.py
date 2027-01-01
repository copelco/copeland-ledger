from pathlib import Path

from copeland_ledger.reports.common import (
    closed_accounts,
    load_ledger,
    load_statement_accounts,
    rollup_account,
)

FIXTURES = Path(__file__).parent / "fixtures"
LEDGER = FIXTURES / "synthetic_stale.beancount"
ACCOUNTS = FIXTURES / "accounts.yaml"


def test_load_ledger_returns_entries_and_errors():
    entries, errors, options = load_ledger(LEDGER)
    assert len(entries) > 0
    # The fixture contains one intentionally failing balance assertion.
    assert len(errors) == 1
    assert "Assets:Bank:Savings" in str(errors[0])
    assert "operating_currency" in options


def test_load_ledger_takes_str_path():
    entries, errors, options = load_ledger(str(LEDGER))
    assert len(entries) > 0


def test_load_statement_accounts():
    accounts = load_statement_accounts(ACCOUNTS)
    assert [a.bean_account for a in accounts] == [
        "Assets:Bank:Checking",
        "Assets:Retirement:Fund",
        "Assets:Old:Account",
    ]
    by_name = {a.bean_account: a for a in accounts}
    assert by_name["Assets:Retirement:Fund"].cadence == "quarterly"
    assert by_name["Assets:Bank:Checking"].cadence is None


def test_closed_accounts():
    entries, _, _ = load_ledger(LEDGER)
    assert closed_accounts(entries) == {"Assets:Old:Account"}


def test_rollup_exact_match():
    assert (
        rollup_account("Assets:Bank:Checking", ["Assets:Bank:Checking"]) == "Assets:Bank:Checking"
    )


def test_rollup_sub_account():
    statement_accounts = ["Assets:Retirement:Fund"]
    assert (
        rollup_account("Assets:Retirement:Fund:Cash", statement_accounts)
        == "Assets:Retirement:Fund"
    )
    assert (
        rollup_account("Assets:Retirement:Fund:TICKERA", statement_accounts)
        == "Assets:Retirement:Fund"
    )


def test_rollup_longest_match_wins():
    statement_accounts = ["Assets:Bank", "Assets:Bank:Checking"]
    assert rollup_account("Assets:Bank:Checking:Sub", statement_accounts) == "Assets:Bank:Checking"


def test_rollup_no_match():
    assert rollup_account("Assets:Other:Account", ["Assets:Bank:Checking"]) is None
