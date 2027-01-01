from collections.abc import Sequence
from pathlib import Path

import yaml
from beancount import loader
from beancount.core import data

from copeland_ledger.config import Account, Config


def load_ledger(path: Path | str) -> tuple[list[data.Directive], list[Exception], dict]:
    """Load a ledger, returning beancount's validation errors instead of raising."""
    return loader.load_file(str(path))


def load_statement_accounts(path: Path | str) -> list[Account]:
    """Load the statement accounts declared in an accounts.yaml file."""
    config = Config.model_validate(yaml.safe_load(Path(path).read_text()))
    return config.accounts


def closed_accounts(entries: Sequence[data.Directive]) -> set[str]:
    """Return the accounts with a Close directive."""
    return {entry.account for entry in entries if isinstance(entry, data.Close)}


def rollup_account(account: str, statement_accounts: Sequence[str]) -> str | None:
    """Map a leaf account to the longest statement account that contains it."""
    for statement in sorted(statement_accounts, key=len, reverse=True):
        if account == statement or account.startswith(statement + ":"):
            return statement
    return None
