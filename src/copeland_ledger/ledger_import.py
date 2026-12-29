"""Add bank transactions to the yearly ledger files, above each account's marker."""

import datetime as dt
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from beancount.core import data
from beancount.parser import parser, printer
from beangulp import extract, identify, utils

from copeland_ledger.config import Account


class LedgerError(Exception):
    """The ledger is not in a state that allows the import."""


@dataclass
class Balance:
    date: dt.date
    amount: Decimal
    currency: str


@dataclass
class Statement:
    name: str
    account: Account
    entries: list[data.Transaction]  # sorted by date
    balance: Balance | None = None


def read_statements(src, importers: list, accounts: list[Account]) -> list[Statement]:
    """Extract every recognized file, oldest first. importers[i] serves accounts[i]."""
    statements = []
    for filename in utils.walk(list(src)):
        if os.path.getsize(filename) > identify.FILE_TOO_LARGE_THRESHOLD:
            continue
        importer = identify.identify(importers, filename)
        if importer is None:
            continue
        entries = extract.extract_from_file(importer, filename, [])
        if not entries:
            continue
        account = accounts[importers.index(importer)]
        entries = sorted(entries, key=lambda e: e.date)
        stmt = getattr(importer, "statement", None)
        balance = None
        if stmt is not None and stmt.balance_amount is not None and stmt.balance_date is not None:
            balance = Balance(stmt.balance_date, stmt.balance_amount, stmt.currency)
        statements.append(Statement(os.path.basename(filename), account, entries, balance))
    return sorted(statements, key=lambda s: s.entries[0].date)


class Ledger:
    """In-memory edits to the yearly ledger files. save() applies them atomically."""

    def __init__(self, accounts_dir: Path):
        self._texts = {
            path: path.read_text(encoding="utf-8")
            for path in sorted(accounts_dir.glob("*.beancount"))
            if not path.name.endswith(".prices.beancount")
        }
        self._changed: set[Path] = set()

    def cutoff(self, account: str) -> dt.date:
        """Return the first date not covered by a balance assertion or an earlier import."""
        covered = [dt.date.min]
        for path in self._texts:
            # Assertions apply at day start, so that day is still new
            covered.extend(
                entry.date
                for entry in self._entries(path)
                if isinstance(entry, data.Balance) and entry.account == account
            )
        comment = rf"^; imported {re.escape(account)} through (\S+)$"
        for text in self._texts.values():
            for through in re.findall(comment, text, re.MULTILINE):
                covered.append(dt.date.fromisoformat(through) + dt.timedelta(days=1))
        return max(covered)

    def insert(
        self,
        account: Account,
        entries: list[data.Transaction],
        balance: Balance | None = None,
    ) -> tuple[Path, str]:
        """Add a section above the account's marker. Return the file and the new text."""
        path, index = self._find_marker(account.bean_account)
        first, last = entries[0].date, entries[-1].date
        if path.stem != str(last.year):
            raise LedgerError(f"move the marker to {last.year}.beancount first")

        title = account.section_name or account.bean_account
        section = "\n".join(
            [
                f"*** {title} {first:%Y-%m}",
                f"; imported {account.bean_account} through {last}",
                _render(entries),
            ]
        )
        if balance is not None:
            # Liability accounts carry negative balances; OFX reports BALAMT positive
            amount = (
                -balance.amount
                if account.bean_account.startswith("Liabilities")
                else balance.amount
            )
            section += (
                f"\n{balance.date} balance {account.bean_account}  {amount} {balance.currency}"
            )
        lines = self._texts[path].splitlines()
        lines[index:index] = [*section.splitlines(), ""]
        self._texts[path] = "\n".join(lines) + "\n"
        self._changed.add(path)
        return path, section

    def save(self) -> None:
        """Write the changed files atomically."""
        for path in sorted(self._changed):
            temp = path.with_name(path.name + ".tmp")
            temp.write_text(self._texts[path], encoding="utf-8")
            temp.replace(path)

    def _entries(self, path: Path) -> list:
        entries, _, _ = parser.parse_string(self._texts[path])
        return entries

    def _find_marker(self, account: str) -> tuple[Path, int]:
        found = [
            (path, entry.meta["lineno"] - 1)
            for path in self._texts
            for entry in self._entries(path)
            if _is_marker(entry, account)
        ]
        if len(found) != 1:
            raise LedgerError(
                f'expected one insert-entry marker for "^{account}$", found {len(found)}'
            )
        return found[0]


def _is_marker(entry, account: str) -> bool:
    if not isinstance(entry, data.Custom) or entry.type != "fava-option":
        return False
    return [v.value for v in entry.values] == ["insert-entry", f"^{account}$"]


def _render(entries: list[data.Transaction]) -> str:
    return "\n".join(printer.format_entry(entry) for entry in entries).rstrip()
