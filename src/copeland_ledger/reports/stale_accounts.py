import datetime as dt
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import click
from beancount.core import data

from copeland_ledger.config import Account
from copeland_ledger.reports.common import (
    closed_accounts,
    load_ledger,
    load_statement_accounts,
    rollup_account,
)

MONTHLY_DAYS = 35
QUARTERLY_DAYS = 100

DOC_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


@dataclass(frozen=True)
class StaleReport:
    """Staleness of one statement account as of a reference date."""

    account: str
    cadence: str
    threshold_days: int
    last_activity: dt.date | None
    last_assertion: dt.date | None
    days_since: int | None
    stale: bool
    latest_document: dt.date | None


def threshold_days(account: Account) -> int:
    """Resolve the stale threshold from the account's cadence (monthly is the default)."""
    if (account.cadence or "monthly").lower() == "quarterly":
        return QUARTERLY_DAYS
    return MONTHLY_DAYS


def latest_document_date(documents: Path | None, account: str) -> dt.date | None:
    """Newest YYYY-MM-DD-prefixed filename under documents/<account-path>/, if any."""
    if documents is None:
        return None
    account_dir = documents.joinpath(*account.split(":"))
    if not account_dir.is_dir():
        return None
    dates = []
    for path in account_dir.iterdir():
        match = DOC_DATE.match(path.name)
        if match:
            try:
                dates.append(dt.date(int(match[1]), int(match[2]), int(match[3])))
            except ValueError:
                # A date-looking prefix that is not a real date (e.g. 2023-02-30).
                continue
    return max(dates) if dates else None


def staleness_report(
    entries: Sequence[data.Directive],
    accounts: Sequence[Account],
    as_of: dt.date,
    documents: Path | None = None,
) -> list[StaleReport]:
    """Build a staleness report for every active statement account.

    Accounts with a Close directive are excluded. Sub-account activity rolls up
    to the longest matching statement account. Accounts with no transactions
    fall back to their last balance assertion, and to stale when they have
    neither.
    """
    statement_names = [account.bean_account for account in accounts]
    closed = closed_accounts(entries)

    last_transaction: dict[str, dt.date] = {}
    last_balance: dict[str, dt.date] = {}
    for entry in entries:
        if isinstance(entry, data.Transaction):
            accounts_here = {
                rollup_account(posting.account, statement_names) for posting in entry.postings
            }
            for statement in accounts_here:
                if statement is not None:
                    last_transaction[statement] = max(
                        last_transaction.get(statement, entry.date), entry.date
                    )
        elif isinstance(entry, data.Balance):
            statement = rollup_account(entry.account, statement_names)
            if statement is not None:
                last_balance[statement] = max(last_balance.get(statement, entry.date), entry.date)

    reports = []
    for account in accounts:
        if account.bean_account in closed:
            continue
        activity = last_transaction.get(account.bean_account) or last_balance.get(
            account.bean_account
        )
        days_since = (as_of - activity).days if activity is not None else None
        threshold = threshold_days(account)
        reports.append(
            StaleReport(
                account=account.bean_account,
                cadence=(account.cadence or "monthly").lower(),
                threshold_days=threshold,
                last_activity=last_transaction.get(account.bean_account),
                last_assertion=last_balance.get(account.bean_account),
                days_since=days_since,
                stale=days_since is None or days_since > threshold,
                latest_document=latest_document_date(documents, account.bean_account),
            )
        )

    reports.sort(
        key=lambda r: (not r.stale, r.days_since is not None, -(r.days_since or 0), r.account)
    )
    return reports


def _fmt(value: dt.date | None) -> str:
    return value.isoformat() if value is not None else "-"


@click.command()
def main():
    """Report how stale each statement account is, most stale first.

    Reads $LEDGER_HOME/ledger.beancount, $LEDGER_HOME/accounts.yaml, and
    archived statements under $LEDGER_HOME/documents.
    """
    home = os.environ.get("LEDGER_HOME")
    if home is None:
        raise click.UsageError("Set LEDGER_HOME to the directory containing ledger.beancount.")
    home = Path(home)

    entries, errors, _options = load_ledger(home / "ledger.beancount")
    if errors:
        click.echo(f"{len(errors)} ledger validation error(s) ignored; see bean-check", err=True)
    statement_accounts = load_statement_accounts(home / "accounts.yaml")
    for account in statement_accounts:
        if account.cadence is not None and account.cadence.lower() not in ("monthly", "quarterly"):
            click.echo(
                f"warning: unknown cadence {account.cadence!r} for {account.bean_account}; using monthly",
                err=True,
            )
    report = staleness_report(
        entries, statement_accounts, dt.date.today(), documents=home / "documents"
    )

    width = max((len(r.account) for r in report), default=0)
    for r in report:
        days = f"{r.days_since}d" if r.days_since is not None else "-"
        line = (
            f"[{'STALE' if r.stale else 'OK'}] {r.account:<{width}} "
            f"last={_fmt(r.last_activity)} bal={_fmt(r.last_assertion)} {days:>5} "
            f"doc={_fmt(r.latest_document)}"
        )
        click.echo(line)
