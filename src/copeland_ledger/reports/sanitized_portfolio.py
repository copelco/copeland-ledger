"""Sanitized portfolio export: percentage-only holdings summary, no amounts or names."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from beancount.core import data
from beancount.core import position as beancount_position
from beancount.core import prices as beancount_prices
from beancount.core.convert import convert_position, get_cost
from beancount.core.inventory import Amount, Position

from copeland_ledger.config import Account, Config
from copeland_ledger.reports.common import closed_accounts

# Words that appear in account paths but carry no identity.
GENERIC_SEGMENTS = {"Assets", "Liabilities", "Equity", "Expenses", "Income", "US", "Cash"}
# Common ISO-4217 codes the gate rejects outright; tickers must never be added here.
CURRENCY_CODES = {"USD", "EUR", "GBP", "CAD", "AUD", "JPY", "CHF", "SEK", "NOK", "NZD", "MXN"}


@dataclass(frozen=True)
class PositionReport:
    ticker: str
    org: str | None
    asset_class: str | None
    weight_pct_of_total: float
    weight_pct_of_account: float
    unrealized_gain_pct: float | None


@dataclass(frozen=True)
class AccountReport:
    """One (tax_type, owner) bucket; the raw account paths must never be rendered."""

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


def _resolve(investment_accounts: Sequence[Account], account: str) -> Account:
    """Longest-prefix match for a scoped account; fail closed when unmapped."""
    matches = [
        mapped
        for mapped in investment_accounts
        if account == mapped.bean_account or account.startswith(mapped.bean_account + ":")
    ]
    if not matches:
        raise ValueError(
            f"unmapped investment account {account!r}: set tax_type on it in accounts.yaml"
        )
    return max(matches, key=lambda mapped: len(mapped.bean_account))


def build_portfolio(
    entries: Sequence[data.Directive], config: Config
) -> tuple[PortfolioReport, list[str]]:
    """Build the percentage-only portfolio report. Returns (report, warnings)."""
    if config.base_currency is None:
        raise ValueError("base_currency is not set in accounts.yaml")
    if not config.investment_prefixes:
        raise ValueError("investment_prefixes is not set in accounts.yaml")
    warnings: list[str] = []
    investment_accounts = [account for account in config.accounts if account.tax_type]
    open_accounts = {e.account for e in entries if isinstance(e, data.Open)} - closed_accounts(
        entries
    )
    scoped = {
        account for account in open_accounts if _in_scope(account, config.investment_prefixes)
    }
    resolution = {account: _resolve(investment_accounts, account) for account in scoped}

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
            Position(Amount(net_number, commodity)), config.base_currency, price_map
        )
        if value.currency != config.base_currency:
            raise ValueError(f"no price to convert {commodity} to {config.base_currency}")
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

    # Group sub-accounts by their mapped statement account.
    by_mapped: dict[str, list[tuple[str, float, float]]] = {}
    for account in sorted(sub_values):
        mapped = resolution[account]
        by_mapped.setdefault(mapped.bean_account, []).extend(sub_values[account])

    # Merge real accounts that share (tax_type, owner) into one bucket; the report
    # shows one row per bucket. Parts carry their real account's value, org and
    # taxable flag so per-account percentages and gains stay meaningful.
    buckets: dict[
        tuple[str, str | None], dict[str, list[tuple[float, float, float, str | None, bool]]]
    ] = {}
    for prefix in sorted(by_mapped):
        mapped = next(a for a in investment_accounts if a.bean_account == prefix)
        account_value = sum(value for _, value, _ in by_mapped[prefix])
        bucket = buckets.setdefault((mapped.tax_type, mapped.owner), {})
        for commodity, value, cost in by_mapped[prefix]:
            bucket.setdefault(commodity, []).append(
                (value, cost, account_value, mapped.org, mapped.taxable)
            )

    accounts: list[AccountReport] = []
    for tax_type, owner in sorted(buckets):
        by_commodity = buckets[(tax_type, owner)]
        bucket_value = sum(value for parts in by_commodity.values() for value, *_ in parts)
        positions: list[PositionReport] = []
        for commodity in sorted(by_commodity):
            parts = by_commodity[commodity]
            value = sum(part[0] for part in parts)
            cost = sum(part[1] for part in parts)
            orgs = sorted({part[3] for part in parts if part[3]})
            # Single real account: % within that account. Merged ticker: % within the bucket.
            base = parts[0][2] if len(parts) == 1 else bucket_value
            positions.append(
                PositionReport(
                    ticker=commodity,
                    org="/".join(orgs) if orgs else None,
                    asset_class=(
                        config.asset_classes.get(commodity)
                        or ("cash" if commodity == config.base_currency else None)
                    ),
                    weight_pct_of_total=round(float(100 * value / total), 1),
                    weight_pct_of_account=round(float(100 * value / base), 1),
                    unrealized_gain_pct=(
                        round(float(100 * (value - cost) / cost), 1)
                        if cost and all(part[4] for part in parts)
                        else None
                    ),
                )
            )
        for position in positions:
            if position.asset_class is None:
                warnings.append(
                    f"unclassified ticker {position.ticker}: add it to asset_classes in accounts.yaml"
                )
        label = tax_type + (f" ({owner})" if owner else "")
        accounts.append(
            AccountReport(
                label=label,
                tax_type=tax_type,
                owner=owner,
                weight_pct=round(float(100 * bucket_value / total), 1),
                positions=positions,
            )
        )

    accounts.sort(key=lambda a: (-a.weight_pct, a.label))
    return PortfolioReport(accounts=accounts, base_currency=config.base_currency), warnings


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


def render_markdown(report: PortfolioReport, include_orgs: bool = False) -> str:
    """Deterministic Markdown: labels, percentages, tickers and asset classes only.

    With include_orgs, institution names are added as a column and the output is
    no longer sanitized; the caller is responsible for the redaction gate.
    """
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

    lines += [
        "",
        "## Positions",
        "",
    ]
    if include_orgs:
        lines += [
            "| account | org | ticker | asset_class | pct_of_total | pct_of_account | unrealized_gain_pct |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    else:
        lines += [
            "| account | ticker | asset_class | pct_of_total | pct_of_account | unrealized_gain_pct |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    for account in accounts:
        for position in account.positions:
            gain = (
                f"{position.unrealized_gain_pct:+.1f}%"
                if position.unrealized_gain_pct is not None
                else "-"
            )
            asset_class = position.asset_class or "-"
            ticker = "cash" if position.ticker == report.base_currency else position.ticker
            org = f" | {position.org or '-'}" if include_orgs else ""
            lines.append(
                f"| {account.label}{org} | {ticker} | {asset_class}"
                f" | {position.weight_pct_of_total:.1f}%"
                f" | {position.weight_pct_of_account:.1f}% | {gain} |"
            )
    return "\n".join(lines) + "\n"
