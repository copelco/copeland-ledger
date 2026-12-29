import datetime as dt
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import click
import yaml
from beangulp import _archive, _extract, _identify, _importer
from beangulp import extract as beangulp_extract
from beangulp import identify as beangulp_identify
from beangulp import utils as beangulp_utils

from copeland_ledger import journal, sections
from copeland_ledger.config import Account, Config
from copeland_ledger.importers.pdf_archive import PdfArchiver
from copeland_ledger.importers.qfx import QfxImporter

NEW_YEAR_FILE_HEADER = ";; -*- mode: beancount -*-\n"


@dataclass
class IngestWrapper:
    importers: list
    hooks: list | None = None
    accounts: list[Account] | None = None
    raw_importers: list | None = None


@click.group()
@click.option(
    "--ledger-home",
    envvar="LEDGER_HOME",
    type=click.Path(exists=True, file_okay=False, dir_okay=True, path_type=Path),
    help="Root directory for ledger files.",
)
@click.option(
    "--config",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Path to config YAML file. Defaults to <ledger-home>/accounts.yaml.",
)
@click.pass_context
def main(ctx: click.Context, ledger_home: Path, config: Path | None):
    """Import ledger data using beangulp."""
    if ledger_home is None:
        raise click.UsageError(
            "No value for --ledger-home. Set the LEDGER_HOME environment variable "
            "or pass --ledger-home PATH."
        )
    config = config or (ledger_home / "accounts.yaml")
    if not config.is_file():
        raise click.BadParameter(f"Config file not found: {config}", param_hint="'--config'")

    ledger_config = Config.model_validate(yaml.safe_load(config.read_text()))
    accounts = ledger_config.accounts
    qfx_importers = [
        QfxImporter(
            bean_account=account.bean_account,
            org=account.org,
            acctid_suffix=account.acctid_suffix,
        )
        for account in accounts
    ]
    pdf_archivers = [PdfArchiver(config=account) for account in accounts]
    raw_importers = qfx_importers + pdf_archivers
    importers = [_importer(i) for i in raw_importers]
    ctx.obj = IngestWrapper(
        importers=importers,
        hooks=[],
        accounts=accounts,
        raw_importers=qfx_importers,
    )

    # Inject dynamic default arguments for the native beangulp subcommands
    downloads = (str(ledger_home / "downloads"),)
    ctx.default_map = {
        "identify": {"src": downloads},
        "extract": {"src": downloads},
        "archive": {
            "src": downloads,
            "destination": str(ledger_home / "documents"),
        },
        "import": {"src": downloads},
    }


main.add_command(_identify, name="identify")
main.add_command(_extract, name="extract")
main.add_command(_archive, name="archive")


def _relative(ledger_home: Path, target: Path) -> str:
    try:
        return target.relative_to(ledger_home).as_posix()
    except ValueError:
        return str(target)


def _derive_year_source(root_journal: Path) -> Path | None:
    """Find the last year-named include in the root journal, as a fallback source for yearly files."""
    source = None
    for line in root_journal.read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith('include "') and re.search(r"\d{4}", stripped):
            source = stripped[len('include "') : -1]
    return root_journal.parent / source if source else None


BALANCE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) balance (\S+)")
TXN_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) [^\w\s]")
POSTING_RE = re.compile(r"^  (\S+)\s+(-?\d[\d,]*(?:\.\d+)?)\s+(\S+?)(?:\s+;.*)?$")


@dataclass
class LedgerScan:
    """One pass over the yearly files: balance assertions and entry postings per account.

    balances: account -> list of (date, 1-based line number, file)
    entries: first-posting account -> list of (date, {account: amount})
    """

    balances: dict[str, list[tuple[dt.date, int, Path]]] = field(default_factory=dict)
    entries: dict[str, list[tuple[dt.date, dict[str, Decimal]]]] = field(default_factory=dict)


def _scan_ledger(accounts_dir: Path) -> LedgerScan:
    """Scan yearly files line by line for balance assertions and entry postings."""
    scan = LedgerScan()
    for path in sorted(accounts_dir.glob("*.beancount")):
        if path.name.endswith(".prices.beancount"):
            continue
        txn_date, postings = None, None
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            m = BALANCE_RE.match(line)
            if m:
                scan.balances.setdefault(m[2], []).append(
                    (dt.date.fromisoformat(m[1]), lineno, path)
                )
                txn_date, postings = None, None
                continue
            m = TXN_RE.match(line)
            if m:
                txn_date, postings = dt.date.fromisoformat(m[1]), {}
                continue
            if txn_date is not None and (m := POSTING_RE.match(line)):
                if not postings:
                    scan.entries.setdefault(m[1], []).append((txn_date, postings))
                postings[m[1]] = Decimal(m[2].replace(",", ""))
    for account in scan.balances:
        scan.balances[account].sort(key=lambda b: b[0])
    return scan


def _amounts_close(a: Decimal, b: Decimal, epsilon: Decimal = Decimal("0.05")) -> bool:
    if a == 0 and b == 0:
        return True
    diff = abs(a / b) if b != 0 else abs(b / a)
    if diff < 1:
        diff = 1 / diff
    return (diff - 1) < epsilon


def _record(entry):
    """Reduce an entry to (date, {account: amount}) for text-level comparison."""
    return entry.date, {p.account: p.units.number for p in entry.postings}


def _is_duplicate(record, existing: list[tuple[dt.date, dict[str, Decimal]]]) -> bool:
    """beangulp's heuristic dedup on plain records: dates within 2 days, at least one
    common account within 5%, account sets equal or one a subset of the other."""
    date, new_map = record
    for ex_date, ex_map in existing:
        if abs((date - ex_date).days) > 2:
            continue
        common = set(new_map) & set(ex_map)
        if not common or not any(_amounts_close(new_map[a], ex_map[a]) for a in common):
            continue
        if set(new_map) <= set(ex_map) or set(ex_map) <= set(new_map):
            return True
    return False


def _format_txn(entry) -> str:
    """Render one entry the way the ledger stores it: date, flag, payee, postings."""
    payee = entry.payee or entry.narration or ""
    lines = [f'{entry.date.isoformat()} {entry.flag or "*"} "{payee}"']
    lines.extend(f"  {p.account}  {p.units.number} {p.units.currency}" for p in entry.postings)
    return "\n".join(lines)


@dataclass
class Plan:
    """One statement period ready to be rendered or written."""

    target: Path
    line: int
    block: str
    label: str
    period: sections.Period
    boundaries: list[dt.date]


def _plans_for_accounts(
    accounts: list[Account],
    kept: dict[str, list],
    scan: LedgerScan,
    root_journal: Path,
) -> list[Plan] | None:
    """Split each account's new entries into periods and resolve each splice.

    Returns None when a year file cannot be derived (the error is already printed).
    """
    plans: list[Plan] = []
    for account in accounts:
        entries = kept.get(account.bean_account)
        if not entries:
            continue
        if not account.section_name:
            click.echo(
                f"warning: no section_name configured for {account.bean_account}; skipping account"
            )
            continue
        entries.sort(key=lambda e: e.date)
        balances = scan.balances.get(account.bean_account, [])
        boundaries = []
        if len(balances) >= 3:
            anchor = sections.anchor_day([d for d, _, _ in balances])
            if anchor is not None:
                boundaries = sections.predict_boundaries(balances[-1][0], anchor, entries[-1].date)
        periods = (
            sections.split_by_period(entries, balances[-1][0], boundaries)
            if balances
            else [sections.Period(start=entries[0].date, entries=entries, closing=None)]
        )
        for period in periods:
            first = period.entries[0].date
            if period.closing is not None:
                # A closed period's section lives in the file holding its closing assertion.
                _, lineno, target = next(b for b in balances if b[0] == period.closing)
                line, label = lineno - 1, f"closed before {period.closing}"
            else:
                source = Path(balances[-1][2]) if balances else _derive_year_source(root_journal)
                if source is None:
                    click.echo(
                        f"error: cannot derive a yearly file for {account.bean_account}; "
                        "no balance assertions and no year-named include in the root journal",
                        err=True,
                    )
                    return None
                target = journal.resolve_year_file(source, first.year)
                current = target.read_text() if target.is_file() else NEW_YEAR_FILE_HEADER
                after = max((n for _, n, f in balances if f == target), default=None)
                line = journal.resolve_open_insertion(current, account.section_name, first, after)
                label = f"*** {account.section_name} {first:%Y-%m}"
            block = "\n\n".join(_format_txn(e) for e in period.entries)
            if period.closing is None and not any(
                ln.startswith(label) for ln in current.splitlines()
            ):
                block = f"{label}\n\n{block}"
            plans.append(Plan(target, line, block, label, period, boundaries))
    return plans


def _render_plan(
    plans: list[Plan],
    file_counts: list[tuple[str, int, int]],
    created: list[Path],
    root_journal: Path,
    ledger_home: Path,
    src: tuple[str, ...],
) -> str:
    out = []
    for target in created:
        out.append(
            f"create {_relative(ledger_home, target)} and add include to {root_journal.name}"
        )
    for plan in plans:
        first = plan.period.entries[0].date
        last = plan.period.entries[-1].date
        rng = str(first) if first == last else f"{first}..{last}"
        line = (
            f"{_relative(ledger_home, plan.target)}: {plan.label} "
            f"| {len(plan.period.entries)} entries | {rng}"
        )
        if plan.boundaries:
            line += " | predicted boundaries: " + ", ".join(str(b) for b in plan.boundaries)
        out.append(line)
    for name, fresh, dupes in file_counts:
        out.append(f"{name}: {fresh} new, {dupes} duplicate")
    if not file_counts and not plans:
        out.append("no files identified in " + " ".join(src))
    for plan in plans:
        if plan.period.closing is not None:
            out.append(
                f"re-check balance assertion {plan.period.closing} in "
                f"{_relative(ledger_home, plan.target)}"
            )
    return "\n".join(out)


def _apply_plans(
    plans: list[Plan], created: list[Path], root_journal: Path, ledger_home: Path
) -> None:
    by_target: dict[Path, list[tuple[int, int, str]]] = {}
    for seq, plan in enumerate(plans):
        by_target.setdefault(plan.target, []).append((plan.line, seq, plan.block))
    for target, ops in by_target.items():
        text = target.read_text() if target.is_file() else NEW_YEAR_FILE_HEADER
        lines = text.splitlines()
        for line, _seq, block in sorted(ops, key=lambda o: (-o[0], -o[1])):
            lines[line:line] = block.splitlines()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines) + ("\n" if text.endswith("\n") else ""))
    if created:
        root_text = root_journal.read_text()
        for target in created:
            root_text = journal.ensure_include(
                root_text, target.relative_to(ledger_home).as_posix()
            )
        root_journal.write_text(root_text)


@main.command("import")
@click.argument("src", nargs=-1, type=click.Path(exists=True))
@click.option("--write", is_flag=True, default=False, help="Apply the plan to the ledger files.")
@click.pass_context
def import_command(ctx: click.Context, src: tuple[str, ...], write: bool):
    """Insert extracted transactions into the ledger statement sections.

    Dry run by default: prints the plan per statement period. Pass --write to
    apply it. Deduplicates against entries already in the yearly files.
    """
    ledger_home: Path = ctx.parent.params["ledger_home"]
    accounts: list[Account] = ctx.obj.accounts or []
    importers: list = ctx.obj.raw_importers or []
    root_journal = ledger_home / "ledger.beancount"
    scan = _scan_ledger(ledger_home / "accounts")

    # Extract from each identified file, deduping against the ledger and
    # against entries already kept earlier in this run.
    to_account = dict(zip(map(id, importers), accounts, strict=True))
    kept: dict[str, list] = {}
    kept_records: dict[str, list] = {}
    file_counts: list[tuple[str, int, int]] = []
    for filename in beangulp_utils.walk(list(src)):
        if os.path.getsize(filename) > beangulp_identify.FILE_TOO_LARGE_THRESHOLD:
            continue
        importer = beangulp_identify.identify(importers, filename)
        if importer is None:
            continue
        acct_name = to_account[id(importer)].bean_account
        extracted = beangulp_extract.extract_from_file(importer, filename, [])
        records = scan.entries.get(acct_name, []) + kept_records.get(acct_name, [])
        fresh = [e for e in extracted if not _is_duplicate(_record(e), records)]
        kept.setdefault(acct_name, []).extend(fresh)
        kept_records.setdefault(acct_name, []).extend(_record(e) for e in fresh)
        file_counts.append((os.path.basename(filename), len(fresh), len(extracted) - len(fresh)))

    plans = _plans_for_accounts(accounts, kept, scan, root_journal)
    if plans is None:
        return 1
    created: list[Path] = []
    for plan in plans:
        if not plan.target.is_file() and plan.target not in created:
            created.append(plan.target)
    click.echo(_render_plan(plans, file_counts, created, root_journal, ledger_home, src))
    if write:
        _apply_plans(plans, created, root_journal, ledger_home)
    return 0


if __name__ == "__main__":
    main()
