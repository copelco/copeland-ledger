import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl
from beancount.core import data

from copeland_ledger.config import Account
from copeland_ledger.reports.common import closed_accounts, rollup_account

MONTHLY_DAYS = 35
QUARTERLY_DAYS = 100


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


def threshold_days(account: Account) -> int:
    """Resolve the stale threshold from the account's cadence (monthly is the default)."""
    if (account.cadence or "monthly").lower() == "quarterly":
        return QUARTERLY_DAYS
    return MONTHLY_DAYS


def staleness_report(
    entries: Sequence[data.Directive],
    accounts: Sequence[Account],
    as_of: dt.date,
) -> list[StaleReport]:
    """Build a staleness report for every active statement account.

    Accounts with a Close directive are excluded. Sub-account activity rolls up
    to the longest matching statement account. Accounts with no transactions
    use their last balance assertion, or count as stale when they have neither.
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
            )
        )

    reports.sort(
        key=lambda r: (not r.stale, r.days_since is not None, -(r.days_since or 0), r.account)
    )
    return reports


def to_frame(report: list[StaleReport]) -> pl.DataFrame:
    """Convert the report to a frame: one row per account, stale first."""
    return pl.DataFrame(
        [
            {
                "account": r.account,
                "cadence": r.cadence,
                "last_activity": r.last_activity.isoformat()
                if r.last_activity is not None
                else "-",
                "last_assertion": r.last_assertion.isoformat()
                if r.last_assertion is not None
                else "-",
                "days_since": str(r.days_since) if r.days_since is not None else "-",
                "stale": "STALE" if r.stale else "ok",
            }
            for r in report
        ],
        schema={
            "account": pl.Utf8,
            "cadence": pl.Utf8,
            "last_activity": pl.Utf8,
            "last_assertion": pl.Utf8,
            "days_since": pl.Utf8,
            "stale": pl.Utf8,
        },
    )
