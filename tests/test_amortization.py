import datetime as dt
import io
from contextlib import redirect_stdout
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from copeland_ledger.amortization import (
    LoanDetail,
    amortization_table,
    output_beancount_amortization_table,
)
from copeland_ledger.scripts.beanpod import amortization as amortization_cmd

FIXTURES = Path(__file__).parent / "fixtures"


def _loan_a() -> LoanDetail:
    return LoanDetail(
        interest_rate=0.05,
        years=1,
        principal=10000,
        monthly_payment=-856.07,
        start_date=dt.date(2000, 1, 1),
        account_bank="Assets:Checking",
        account_liability="Liabilities:Mortgage",
        account_interest_expense="Expenses:Interest",
        account_escrow="Assets:Escrow",
    )


def _loan_b() -> LoanDetail:
    return LoanDetail(
        interest_rate=0.05,
        years=2,
        principal=200000,
        monthly_payment=-1100,
        addl_principal=100,
        start_date=dt.date(2000, 7, 1),
        account_bank="Assets:Checking",
        account_liability="Liabilities:Mortgage",
        account_interest_expense="Expenses:Interest",
        account_escrow="Assets:Escrow",
    )


def test_loan_detail_from_config_file(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
        loans:
          mortgage:
            interest_rate: 0.05
            years: 10
            principal: 100000
            monthly_payment: 1000
            start_date: 2000-01-01
            account_bank: Assets:Checking
            account_liability: Liabilities:Mortgage
            account_interest_expense: Expenses:Interest
            account_escrow: Assets:Escrow
        """
    )
    loan = LoanDetail.from_config_file(path=config_path, name="mortgage")
    assert loan.interest_rate == 0.05
    assert loan.years == 10
    assert loan.principal == 100000
    assert loan.monthly_payment == -1000
    assert loan.start_date == dt.date(2000, 1, 1)
    assert loan.account_bank == "Assets:Checking"
    assert loan.account_liability == "Liabilities:Mortgage"
    assert loan.account_interest_expense == "Expenses:Interest"
    assert loan.account_escrow == "Assets:Escrow"


def test_amortization_table():
    loan = LoanDetail(
        interest_rate=0.05,
        years=1,
        principal=10000,
        monthly_payment=-856.07,
        start_date=dt.date(2000, 1, 1),
        account_bank="Assets:Checking",
        account_liability="Liabilities:Mortgage",
        account_interest_expense="Expenses:Interest",
        account_escrow="Assets:Escrow",
    )
    df = amortization_table(loan)
    assert df.shape == (12, 9)
    # Sums use approx: polars pairwise summing can differ in the last ulp;
    # per-value bit-identity is pinned by the golden export test.
    assert df["payment"].sum() == pytest.approx(-10272.84)
    assert df["principal"].sum() == pytest.approx(-10000.0)
    assert df["interest"].sum() == pytest.approx(-272.89)
    assert df["principal_addl"].sum() == 0
    assert df["monthly_payment"].sum() == pytest.approx(-10272.84)
    assert df["curr_balance"][-1] == 0


def test_amortization_table_dates_roll_over_years():
    loan = _loan_b()
    dates = amortization_table(loan)["date"].to_list()
    assert dates[:3] == [dt.date(2000, 7, 1), dt.date(2000, 8, 1), dt.date(2000, 9, 1)]
    assert dates[12] == dt.date(2001, 7, 1)
    assert len(dates) == 24


def test_beancount_export_matches_golden():
    for loan, name in (
        (_loan_a(), "amortization_export.txt"),
        (_loan_b(), "amortization_export_addl.txt"),
    ):
        buf = io.StringIO()
        with redirect_stdout(buf):
            output_beancount_amortization_table(amortization_table(loan), loan)
        assert buf.getvalue() == (FIXTURES / name).read_text()


def test_bean_pod_amortization_cli(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "loans": {
                    "mortgage": {
                        "interest_rate": 0.05,
                        "years": 2,
                        "principal": 200000,
                        "monthly_payment": 1100,
                        "addl_principal": 100,
                        "start_date": "2000-07-01",
                        "account_bank": "Assets:Checking",
                        "account_liability": "Liabilities:Mortgage",
                        "account_interest_expense": "Expenses:Interest",
                        "account_escrow": "Assets:Escrow",
                    }
                }
            }
        )
    )
    runner = CliRunner()

    table = amortization_table(_loan_b())
    balances = [f"{x:.2f}" for x in table["curr_balance"]]
    result = runner.invoke(amortization_cmd, ["--config-path", str(cfg), "--show-table"])
    assert result.exit_code == 0
    for value in balances[:1] + balances[12:13] + balances[-1:]:
        assert value in result.output

    result = runner.invoke(amortization_cmd, ["--config-path", str(cfg)])
    assert result.exit_code == 0
    assert result.output == (FIXTURES / "amortization_export_addl.txt").read_text()
