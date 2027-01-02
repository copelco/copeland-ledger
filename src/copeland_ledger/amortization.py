import datetime as dt
from decimal import Decimal
from pathlib import Path

import numpy as np
import numpy_financial as npf
import polars as pl
import yaml
from beancount.core import amount, data, flags
from beancount.parser import printer
from pydantic import BaseModel, field_validator


class LoanDetail(BaseModel):
    """Loan details, including beanount accounts."""

    # Annual interest rate
    interest_rate: float
    # Loan term in years
    years: int
    # Number of payments per year
    payments_year: int = 12
    # Initial loan amount
    principal: float
    # Additional principal payment
    addl_principal: float = 0.0
    # Start date of the loan
    start_date: dt.date
    # Monthly payment including escrow
    monthly_payment: float
    # Loan currency
    currency: str = "USD"
    # Beancount accounts
    account_bank: str
    account_liability: str
    account_interest_expense: str
    account_escrow: str

    @classmethod
    def from_config_file(cls, path: Path, name: str) -> "LoanDetail":
        """Create a Loan object from a YAML config file."""
        config = yaml.safe_load(path.read_text())
        loan = config["loans"][name]
        return cls.model_validate(loan)

    @field_validator("monthly_payment", "addl_principal")
    @classmethod
    def ensure_negative(cls, value: float) -> float:
        """Ensure that the monthly payment and additional principal are negative."""
        return -value if value > 0 else value


def amortization_table(loan: LoanDetail) -> pl.DataFrame:
    """
    Calculate the amortization schedule given the loan details.

    Based on:
    https://github.com/chris1610/pbpython/blob/master/notebooks/Amortization-Model-Article.ipynb

    The math runs in numpy (numpy-financial closed forms) so the values stay
    bit-identical to the original pandas implementation; polars is the frame.
    """
    n = loan.years * loan.payments_year
    periods = np.arange(1, n + 1)
    rate = loan.interest_rate / loan.payments_year

    payment = npf.pmt(rate, n, loan.principal)
    principal = npf.ppmt(rate, periods, n, loan.principal)
    interest = npf.ipmt(rate, periods, n, loan.principal)
    principal_addl = np.full(n, loan.addl_principal)
    monthly_payment = np.full(n, loan.monthly_payment)

    # Cumulative principal payments, clipped so they never exceed the loan
    principal_cum = np.clip(
        np.cumsum(principal + principal_addl), -loan.principal, None
    )
    curr_balance = loan.principal + principal_cum

    # Month-start payment dates
    year, month = loan.start_date.year, loan.start_date.month
    dates = [dt.date(year + (month + i - 1) // 12, (month + i - 1) % 12 + 1, 1) for i in range(n)]

    return pl.DataFrame(
        {
            "date": dates,
            "payment": np.round(payment, 2),
            "principal": np.round(principal, 2),
            "interest": np.round(interest, 2),
            "principal_addl": np.round(principal_addl, 2),
            "monthly_payment": np.round(monthly_payment, 2),
            "curr_balance": np.round(curr_balance, 2),
            "principal_cum": np.round(principal_cum, 2),
            "currency": [loan.currency] * n,
        }
    )


def output_beancount_amortization_table(df: pl.DataFrame, loan: LoanDetail):
    """Output the amortization table as Beancount transactions."""
    entries = []
    for row in df.iter_rows(named=True):
        payment_amount = round(Decimal(row["monthly_payment"]), 2)
        principle_amount = abs(round(Decimal(row["principal"]), 2))
        interest_amount = abs(round(Decimal(row["interest"]), 2))
        currency: str = row["currency"]

        payment = data.Posting(
            account=loan.account_bank,
            units=amount.Amount(number=payment_amount, currency=currency),
            cost=None,
            price=None,
            flag=None,
            meta=None,
        )
        principle = data.Posting(
            account=loan.account_liability,
            units=amount.Amount(number=principle_amount, currency=currency),
            cost=None,
            price=None,
            flag=None,
            meta=None,
        )
        interest = data.Posting(
            account=loan.account_interest_expense,
            units=amount.Amount(number=interest_amount, currency=currency),
            cost=None,
            price=None,
            flag=None,
            meta=None,
        )
        escrow = data.Posting(
            account=loan.account_escrow,
            units=None,
            cost=None,
            price=None,
            flag=None,
            meta=None,
        )
        fileloc = data.new_metadata("<build_transaction>", 0)
        transaction = data.Transaction(
            meta=fileloc,
            date=row["date"],
            flag=flags.FLAG_OKAY,
            payee=None,
            narration="Mortgage payment",
            tags=data.EMPTY_SET,
            links=data.EMPTY_SET,
            postings=[payment, principle, interest, escrow],
        )
        entries.append(transaction)
    printer.print_entries(entries)
