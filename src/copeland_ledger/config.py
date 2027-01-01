import datetime as dt

from pydantic import BaseModel


class PdfArchive(BaseModel):
    """Config to archive PDFs for a given account"""

    org: str


class Account(BaseModel):
    """
    Config for an account to import transactions from.

    Accounts without an acctid_suffix are portfolio-only: they take part in
    reports (stale, portfolio) but no importer is built for them.

    Sample account YAML:
        bean_account: Assets:Example:FirstBank:Checking
        org: First Bank
        acctid_suffix: "1111"
        pdf_archive:
            org: First Bank
        cadence: monthly  # optional; "quarterly" relaxes the stale threshold
        tax_type: roth_ira  # optional; portfolio report label (implies investment)
        owner: owner_1  # optional; anonymous owner tag for the portfolio report
    """

    bean_account: str
    org: str | None = None
    acctid_suffix: str | None = None
    pdf_archive: PdfArchive | None = None
    section_name: str | None = None
    cadence: str | None = None
    tax_type: str | None = None
    taxable: bool = False
    owner: str | None = None


class Loan(BaseModel):
    """Config for a loan."""

    interest_rate: float
    years: int
    principal: float
    monthly_payment: float
    start_date: dt.date
    account_bank: str
    account_liability: str
    account_interest_expense: str
    account_escrow: str


class Config(BaseModel):
    """Config for the ledger."""

    accounts: list[Account]
    loans: dict[str, Loan] | None = None
    base_currency: str | None = None
    investment_prefixes: list[str] = []
    asset_classes: dict[str, str] = {}
