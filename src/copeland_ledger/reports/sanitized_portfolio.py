"""Percentage-only portfolio report for cloud-model review.

Labels and tickers replace account paths and institutions.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl
from beancount.core import data
from beancount.core import position as beancount_position
from beancount.core import prices as beancount_prices
from beancount.core.convert import convert_position, get_cost
from beancount.core.inventory import Amount, Position

from copeland_ledger.config import Account, Config
from copeland_ledger.reports.common import closed_accounts

# Words that appear in account paths but carry no identity.
GENERIC_SEGMENTS = {"Assets", "Liabilities", "Equity", "Expenses", "Income", "US", "Cash"}
# Common ISO-4217 codes the gate rejects outright. Never add tickers.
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
    """One (tax_type, owner) bucket. Raw account paths must not be rendered from it."""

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
    """Longest-path match of a scoped account against the investment account paths."""
    matches = [a for a in investment_accounts if _in_scope(account, [a.bean_account])]
    return max(matches, key=lambda a: len(a.bean_account))


def build_portfolio(
    entries: Sequence[data.Directive], config: Config
) -> tuple[PortfolioReport, list[str]]:
    """Build the percentage-only portfolio report."""
    if config.base_currency is None:
        raise ValueError("base_currency is not set in accounts.yaml")
    warnings: list[str] = []
    investment_accounts = [account for account in config.accounts if account.tax_type]
    open_accounts = {e.account for e in entries if isinstance(e, data.Open)} - closed_accounts(
        entries
    )
    # Investment accounts are scoped by their own bean_account paths; accounts
    # without a tax_type are simply out of scope.
    paths = [account.bean_account for account in investment_accounts]
    scoped = {account for account in open_accounts if _in_scope(account, paths)}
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

    # Mark each sub-account to market in the base currency. Negative balances warn and skip.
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

    by_mapped: dict[str, list[tuple[str, float, float]]] = {}
    for account in sorted(sub_values):
        mapped = resolution[account]
        by_mapped.setdefault(mapped.bean_account, []).extend(sub_values[account])

    # Merge real accounts sharing (tax_type, owner) into one report row.
    # Parts keep their own value, org and taxable flag so per-account percentages
    # and gains stay meaningful.
    buckets: dict[
        tuple[str, str | None], dict[str, list[tuple[float, float, float, str | None, bool]]]
    ] = {}
    for prefix in sorted(by_mapped):
        mapped = next(a for a in investment_accounts if a.bean_account == prefix)
        account_value = sum(value for _, value, _ in by_mapped[prefix])
        bucket = buckets.setdefault((mapped.tax_type, mapped.owner), {})
        for commodity, value, cost in by_mapped[prefix]:
            bucket.setdefault(commodity, []).append(
                (value, cost, account_value, mapped.org, mapped.tax_type == "taxable")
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
    """Account-path segments, minus generic words and tickers."""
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


# Standalone number: not part of a word, decimal, or hyphenated identifier.
_PERCENT_NUMBER = re.compile(r"(?<![\w.\-])\d+(?:\.\d+)?")


def _render_markdown_table(df: pl.DataFrame) -> list[str]:
    """Render a frame as GitHub markdown lines with single-space cells.

    polars pads cells to the column width; normalizing each line keeps the
    output byte-stable (and matches the pre-polars layout).
    """
    with pl.Config(
        tbl_formatting="MARKDOWN",
        tbl_hide_dataframe_shape=True,
        tbl_hide_dtype_separator=True,
        tbl_hide_column_data_types=True,
    ):
        lines = str(df).splitlines()
    rendered = []
    for line in lines:
        cells = [re.sub(r"-{3,}", "---", cell.strip()) for cell in line.strip().strip("|").split("|")]
        rendered.append("| " + " | ".join(cells) + " |")
    return rendered


def assert_sanitized(text: str, forbidden_tokens: set[str]) -> list[str]:
    """Scan rendered report text for leaks. Return the violations, empty when clean."""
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
    """Render the report as deterministic Markdown: labels, percentages, tickers and asset classes.

    Tables render through polars' MARKDOWN formatting; cells are pre-formatted
    strings so the layout stays `:.1f` percentages. With include_orgs, institution
    names are added as a column. The caller skips the redaction gate in that case.
    """
    accounts = sorted(report.accounts, key=lambda a: (-a.weight_pct, a.label))
    lines = ["# Sanitized investment portfolio", "", "## Account allocation", ""]
    lines += _render_markdown_table(
        pl.DataFrame(
            {
                "account": [account.label for account in accounts],
                "weight": [f"{account.weight_pct:.1f}%" for account in accounts],
            }
        )
    )

    rollup: dict[str, float] = {}
    for account in report.accounts:
        for position in account.positions:
            name = position.asset_class or "unclassified"
            rollup[name] = rollup.get(name, 0.0) + position.weight_pct_of_total
    lines += ["", "## Asset classes", ""]
    lines += _render_markdown_table(
        pl.DataFrame(
            {
                "asset_class": sorted(rollup, key=lambda n: (-round(rollup[n], 1), n)),
                "weight": [
                    f"{round(rollup[name], 1):.1f}%"
                    for name in sorted(rollup, key=lambda n: (-round(rollup[n], 1), n))
                ],
            }
        )
    )

    lines += [
        "",
        "## Positions",
        "",
    ]
    position_rows: list[dict[str, str]] = []
    for account in accounts:
        for position in account.positions:
            gain = (
                f"{position.unrealized_gain_pct:+.1f}%"
                if position.unrealized_gain_pct is not None
                else "-"
            )
            asset_class = position.asset_class or "-"
            ticker = "cash" if position.ticker == report.base_currency else position.ticker
            row: dict[str, str] = {"account": account.label, "ticker": ticker}
            if include_orgs:
                row["org"] = position.org or "-"
            row["asset_class"] = asset_class
            row["pct_of_total"] = f"{position.weight_pct_of_total:.1f}%"
            row["pct_of_account"] = f"{position.weight_pct_of_account:.1f}%"
            row["unrealized_gain_pct"] = gain
            position_rows.append(row)
    lines += _render_markdown_table(pl.DataFrame(position_rows))
    return "\n".join(lines) + "\n"
