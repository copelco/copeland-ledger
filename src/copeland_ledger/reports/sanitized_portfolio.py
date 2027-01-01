"""Sanitized portfolio export: percentage-only holdings summary, no amounts or names."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import yaml
from beancount.core import data
from beancount.core import position as beancount_position
from beancount.core import prices as beancount_prices
from beancount.core.convert import convert_position, get_cost
from beancount.core.inventory import Amount, Position
from pydantic import BaseModel

from copeland_ledger.reports.common import closed_accounts

# Words that appear in account paths but carry no identity.
GENERIC_SEGMENTS = {"Assets", "Liabilities", "Equity", "Expenses", "Income", "US", "Cash"}
# Common ISO-4217 codes the gate rejects outright; tickers must never be added here.
CURRENCY_CODES = {"USD", "EUR", "GBP", "CAD", "AUD", "JPY", "CHF", "SEK", "NOK", "NZD", "MXN"}


class MappedAccount(BaseModel):
    """One statement account (by prefix) and how to label it in the report."""

    prefix: str
    tax_type: str
    taxable: bool = False
    owner: str | None = None
    positions: dict[str, str] = {}


class PortfolioMap(BaseModel):
    """The local portfolio_map.yaml: which accounts are investments and how to label them."""

    base_currency: str
    investment_prefixes: list[str]
    accounts: list[MappedAccount]


def load_portfolio_map(path: Path) -> PortfolioMap:
    return PortfolioMap.model_validate(yaml.safe_load(Path(path).read_text()))


@dataclass(frozen=True)
class PositionReport:
    ticker: str
    asset_class: str | None
    weight_pct_of_total: float
    weight_pct_of_account: float
    unrealized_gain_pct: float | None


@dataclass(frozen=True)
class AccountReport:
    prefix: str
    label: str
    tax_type: str
    owner: str | None
    weight_pct: float
    positions: list[PositionReport]


@dataclass(frozen=True)
class PortfolioReport:
    accounts: list[AccountReport]
    base_currency: str


def _in_scope(account: str, prefixes: Sequence[str]) -> bool:
    return any(account == prefix or account.startswith(prefix + ":") for prefix in prefixes)


def _resolve(mapping: PortfolioMap, account: str) -> MappedAccount:
    """Longest-prefix match for a scoped account; fail closed when unmapped."""
    matches = [
        mapped
        for mapped in mapping.accounts
        if account == mapped.prefix or account.startswith(mapped.prefix + ":")
    ]
    if not matches:
        raise ValueError(
            f"unmapped investment account {account!r}: add a matching prefix to portfolio_map.yaml"
        )
    return max(matches, key=lambda mapped: len(mapped.prefix))


def build_portfolio(
    entries: Sequence[data.Directive], mapping: PortfolioMap
) -> tuple[PortfolioReport, list[str]]:
    """Build the percentage-only portfolio report. Returns (report, warnings)."""
    warnings: list[str] = []
    open_accounts = {e.account for e in entries if isinstance(e, data.Open)} - closed_accounts(
        entries
    )
    scoped = {
        account for account in open_accounts if _in_scope(account, mapping.investment_prefixes)
    }
    resolution = {account: _resolve(mapping, account) for account in scoped}

    price_map = beancount_prices.build_price_map(entries)

    # Net units per (account, commodity), with per-posting cost totals.
    units: dict[tuple[str, str], float] = {}
    costs: dict[tuple[str, str], float] = {}
    for entry in entries:
        if not isinstance(entry, data.Transaction):
            continue
        for posting in entry.postings:
            if posting.account not in resolution or not posting.units.number:
                continue
            key = (posting.account, posting.units.currency)
            units[key] = (units.get(key) or 0) + posting.units.number
            cost = get_cost(beancount_position.get_position(posting))
            costs[key] = (costs.get(key) or 0) + cost.number

    # Mark each sub-account to market in the base currency; skip negative balances with a warning.
    sub_values: dict[str, list[tuple[str, float, float]]] = {}
    for (account, commodity), net_number in sorted(units.items()):
        value = convert_position(
            Position(Amount(net_number, commodity)), mapping.base_currency, price_map
        )
        if value.currency != mapping.base_currency:
            raise ValueError(f"no price to convert {commodity} to {mapping.base_currency}")
        cost = costs.get((account, commodity)) or value.number
        if value.number < 0:
            warnings.append(f"skipping negative balance account {account}")
            continue
        if value.number == 0:
            continue
        sub_values.setdefault(account, []).append((commodity, value.number, cost))

    total = sum(sum(value for _, value, _ in values) for values in sub_values.values())
    if total <= 0:
        raise ValueError("no investment value to report under the configured prefixes")

    # Group sub-accounts by their mapped statement account, then report one row per prefix.
    by_mapped: dict[str, list[tuple[str, float, float]]] = {}
    for account in sorted(sub_values):
        mapped = resolution[account]
        by_mapped.setdefault(mapped.prefix, []).extend(sub_values[account])

    accounts: list[AccountReport] = []
    for prefix in sorted(by_mapped):
        mapped = next(m for m in mapping.accounts if m.prefix == prefix)
        values = by_mapped[prefix]
        account_value = sum(value for _, value, _ in values)
        positions = [
            PositionReport(
                ticker=commodity,
                asset_class=(
                    mapped.positions.get(commodity)
                    or ("cash" if commodity == mapping.base_currency else None)
                ),
                weight_pct_of_total=round(float(100 * value / total), 1),
                weight_pct_of_account=round(float(100 * value / account_value), 1),
                unrealized_gain_pct=(
                    round(float(100 * (value - cost) / cost), 1)
                    if mapped.taxable and cost
                    else None
                ),
            )
            for commodity, value, cost in sorted(values)
        ]
        accounts.append(
            AccountReport(
                prefix=mapped.prefix,
                label="",
                tax_type=mapped.tax_type,
                owner=mapped.owner,
                weight_pct=round(float(100 * account_value / total), 1),
                positions=positions,
            )
        )

    # Derived display labels: tax_type plus optional owner, deduplicated. The raw
    # prefix is a real account path and must never be rendered. The largest account
    # gets the plain label; smaller duplicates are suffixed.
    accounts.sort(key=lambda a: (-a.weight_pct, a.prefix))
    counts: dict[str, int] = {}
    base_labels = [a.tax_type + (f" ({a.owner})" if a.owner else "") for a in accounts]
    for base in base_labels:
        counts[base] = counts.get(base, 0) + 1
    seen: dict[str, int] = {}
    labeled = []
    for account, base in zip(accounts, base_labels, strict=True):
        seen[base] = seen.get(base, 0) + 1
        label = base if seen[base] == 1 else f"{base}-{seen[base]}"
        labeled.append(replace(account, label=label))
    return PortfolioReport(accounts=labeled, base_currency=mapping.base_currency), warnings


def redaction_tokens(entries: Sequence[data.Directive], base_currency: str) -> set[str]:
    """Account-path segments that would identify accounts, minus generic words and tickers."""
    tickers: set[str] = set()
    for entry in entries:
        if isinstance(entry, data.Price):
            tickers.add(entry.currency)
        elif isinstance(entry, data.Transaction):
            for posting in entry.postings:
                tickers.add(posting.units.currency)
    segments: set[str] = set()
    for entry in entries:
        if isinstance(entry, (data.Open, data.Close)):
            segments.update(entry.account.split(":"))
    return segments - GENERIC_SEGMENTS - tickers


# Standalone number: not part of a word, decimal, or hyphenated identifier (e.g. a dedup suffix).
_PERCENT_NUMBER = re.compile(r"(?<![\w.\-])\d+(?:\.\d+)?")


def assert_sanitized(text: str, forbidden_tokens: set[str]) -> list[str]:
    """Fail-closed check on rendered report text. Returns a list of violations (empty = clean)."""
    violations: list[str] = []
    if "$" in text:
        violations.append("currency symbol '$' found")
    for code in CURRENCY_CODES:
        if re.search(rf"\b{code}\b", text):
            violations.append(f"currency code {code!r} found")
    for token in sorted(forbidden_tokens):
        if re.search(rf"\b{re.escape(token)}\b", text):
            violations.append(f"forbidden account segment {token!r} found")
    for match in _PERCENT_NUMBER.finditer(text):
        if not text.startswith("%", match.end()):
            violations.append(f"non-percentage number {match.group()!r} found")
    return violations


def render_markdown(report: PortfolioReport) -> str:
    """Deterministic Markdown: labels, percentages, tickers and asset classes only."""
    accounts = sorted(report.accounts, key=lambda a: (-a.weight_pct, a.label))
    lines = ["# Sanitized investment portfolio", "", "## Account allocation", ""]
    lines += ["| account | weight |", "| --- | --- |"]
    for account in accounts:
        lines.append(f"| {account.label} | {account.weight_pct:.1f}% |")

    rollup: dict[str, float] = {}
    for account in report.accounts:
        for position in account.positions:
            name = position.asset_class or "unclassified"
            rollup[name] = rollup.get(name, 0.0) + position.weight_pct_of_total
    lines += ["", "## Asset classes", "", "| asset_class | weight |", "| --- | --- |"]
    for name in sorted(rollup, key=lambda n: (-round(rollup[n], 1), n)):
        lines.append(f"| {name} | {round(rollup[name], 1):.1f}% |")

    lines += ["", "## Positions", ""]
    for account in accounts:
        lines += [f"### {account.label} (tax_type: {account.tax_type})", ""]
        lines += [
            "| ticker | asset_class | pct_of_total | pct_of_account | unrealized_gain_pct |",
            "| --- | --- | --- | --- | --- |",
        ]
        for position in account.positions:
            gain = (
                f"{position.unrealized_gain_pct:+.1f}%"
                if position.unrealized_gain_pct is not None
                else "-"
            )
            asset_class = position.asset_class or "-"
            ticker = "cash" if position.ticker == report.base_currency else position.ticker
            lines.append(
                f"| {ticker} | {asset_class}"
                f" | {position.weight_pct_of_total:.1f}%"
                f" | {position.weight_pct_of_account:.1f}% | {gain} |"
            )
    return "\n".join(lines) + "\n"
