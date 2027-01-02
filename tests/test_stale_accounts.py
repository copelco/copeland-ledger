import datetime as dt
from pathlib import Path

import polars as pl

from copeland_ledger.config import Account
from copeland_ledger.reports.common import load_ledger, load_statement_accounts
from copeland_ledger.reports.stale_accounts import staleness_report, to_frame

FIXTURES = Path(__file__).parent / "fixtures"
LEDGER = FIXTURES / "synthetic_stale.beancount"
ACCOUNTS = FIXTURES / "accounts.yaml"
AS_OF = dt.date(2023, 7, 15)


def report_by_account(**kwargs):
    entries, _, _ = load_ledger(LEDGER)
    accounts = load_statement_accounts(ACCOUNTS)
    report = staleness_report(entries, accounts, AS_OF, **kwargs)
    return {r.account: r for r in report}


def test_last_activity_rolls_up_sub_accounts():
    by_account = report_by_account()
    checking = by_account["Assets:Bank:Checking"]
    assert checking.last_activity == dt.date(2023, 3, 15)
    fund = by_account["Assets:Retirement:Fund"]
    assert fund.last_activity == dt.date(2023, 6, 30)
    assert fund.last_assertion == dt.date(2023, 7, 1)


def test_days_since_uses_as_of():
    by_account = report_by_account()
    assert by_account["Assets:Retirement:Fund"].days_since == 15
    assert by_account["Assets:Bank:Checking"].days_since == 122


def test_closed_accounts_are_excluded():
    by_account = report_by_account()
    assert "Assets:Old:Account" not in by_account


def test_per_cadence_thresholds():
    by_account = report_by_account()
    assert by_account["Assets:Bank:Checking"].threshold_days == 35
    assert by_account["Assets:Retirement:Fund"].threshold_days == 100
    # 122 days idle on a monthly account is stale.
    assert by_account["Assets:Bank:Checking"].stale
    # 15 days idle on a quarterly account is fresh.
    assert not by_account["Assets:Retirement:Fund"].stale


def test_fresh_monthly_account_is_not_stale():
    entries, _, _ = load_ledger(LEDGER)
    accounts = load_statement_accounts(ACCOUNTS)
    report = staleness_report(entries, accounts, dt.date(2023, 4, 1))
    by_account = {r.account: r for r in report}
    # 17 days since the last checking transaction is within the monthly threshold.
    assert not by_account["Assets:Bank:Checking"].stale


def test_sort_stale_first_then_oldest_then_name():
    entries, _, _ = load_ledger(LEDGER)
    accounts = load_statement_accounts(ACCOUNTS)
    report = staleness_report(entries, accounts, AS_OF)
    names = [r.account for r in report]
    assert names == [
        "Assets:Bank:Checking",
        "Assets:Retirement:Fund",
    ]


def test_sort_tie_broken_by_name():
    entries, _, _ = load_ledger(LEDGER)
    a1 = Account(bean_account="Assets:Zed:One", org="Z", acctid_suffix="1")
    a2 = Account(bean_account="Assets:Alpha:Two", org="Z", acctid_suffix="2")
    report = staleness_report(entries, [a1, a2], AS_OF)
    # Both have no activity at all, so days_since ties; sort by name.
    assert [r.account for r in report] == ["Assets:Alpha:Two", "Assets:Zed:One"]


def test_to_frame():
    entries, _, _ = load_ledger(LEDGER)
    accounts = load_statement_accounts(ACCOUNTS)
    df = to_frame(staleness_report(entries, accounts, AS_OF))
    assert df.columns == [
        "account",
        "cadence",
        "last_activity",
        "last_assertion",
        "days_since",
        "stale",
    ]
    assert len(df) == 2
    checking = df.filter(pl.col("account") == "Assets:Bank:Checking").to_dicts()[0]
    assert checking["last_activity"] == "2023-03-15"
    assert checking["last_assertion"] == "2023-02-28"
    assert checking["days_since"] == "122"
    assert checking["stale"] == "STALE"
    fund = df.filter(pl.col("account") == "Assets:Retirement:Fund").to_dicts()[0]
    assert fund["cadence"] == "quarterly"
    assert fund["stale"] == "ok"


def test_to_frame_missing_values():
    entries, _, _ = load_ledger(LEDGER)
    account = Account(bean_account="Assets:Zed:One", org="Z", acctid_suffix="1")
    df = to_frame(staleness_report(entries, [account], AS_OF))
    row = df.to_dicts()[0]
    assert row["last_activity"] == "-"
    assert row["last_assertion"] == "-"
    assert row["days_since"] == "-"
    assert row["stale"] == "STALE"


def make_home(tmp_path):
    (tmp_path / "ledger.beancount").write_text(LEDGER.read_text())
    (tmp_path / "accounts.yaml").write_text(ACCOUNTS.read_text())
    return tmp_path


def run_cli(home):
    from click.testing import CliRunner

    from copeland_ledger.scripts.beangulp_importer import main

    return CliRunner().invoke(main, ["stale"], env={"LEDGER_HOME": str(home)})


def report_lines(result):
    # The group callback logs importer setup at debug level; report rows start with the account name.
    return [
        line
        for line in result.stdout.splitlines()
        if line.lstrip("│").lstrip().startswith("Assets:")
    ]


def test_cli_has_no_options():
    from copeland_ledger.scripts.beangulp_importer import main

    assert main.commands["stale"].params == []


def test_cli_prints_report(tmp_path):
    result = run_cli(make_home(tmp_path))
    assert result.exit_code == 0
    assert "last_activity" in result.stdout
    lines = report_lines(result)
    assert len(lines) == 2
    # The fixture's last activity is in 2023, so both accounts are stale at the report date.
    assert "Assets:Bank:Checking" in lines[0]
    assert "STALE" in lines[0]
    assert "Assets:Retirement:Fund" in lines[1]
    assert "STALE" in lines[1]


def test_cli_output_has_no_debug_logging(tmp_path):
    result = run_cli(make_home(tmp_path))
    assert result.exit_code == 0
    # Report output is the deliverable: no importer init log lines in stdout.
    assert "Initialized" not in result.stdout
    assert "[debug" not in result.stdout


def test_cli_deterministic(tmp_path):
    home = make_home(tmp_path)
    first = report_lines(run_cli(home))
    second = report_lines(run_cli(home))
    assert first == second


def test_cli_reports_validation_errors_to_stderr(tmp_path):
    result = run_cli(make_home(tmp_path))
    assert "1 ledger validation error" in result.stderr


def test_cli_warns_on_unknown_cadence(tmp_path):
    home = make_home(tmp_path)
    text = (home / "accounts.yaml").read_text().replace("cadence: quarterly", "cadence: quartely")
    (home / "accounts.yaml").write_text(text)
    result = run_cli(home)
    assert result.exit_code == 0
    assert "unknown cadence" in result.stderr
    assert "quartely" in result.stderr
