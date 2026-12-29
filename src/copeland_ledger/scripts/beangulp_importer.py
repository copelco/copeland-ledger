import datetime as dt
import os
import re
from dataclasses import dataclass
from pathlib import Path

import click
import yaml
from beancount import loader
from beancount.core import data
from beancount.parser import grammar, lexer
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


@dataclass
class Plan:
    """One statement period ready to be rendered or written."""

    target: Path
    target_existed: bool
    line: int
    block_lines: list[str]
    period: sections.Period
    header_prefix: str
    first: dt.date
    last: dt.date
    boundaries: list[dt.date]


class PlanError(Exception):
    """A planning error that aborts the import before anything is written."""


def _load_journal(
    root_journal: Path,
) -> tuple[list[data.Transaction], dict[str, list[data.Balance]]]:
    """Load the journal once; exit 1 on parse errors. Returns transactions and balances per account."""
    loaded, errors, _options = loader.load_file(str(root_journal))
    parse_errors = [
        e for e in errors if isinstance(e, (lexer.LexerError, grammar.ParserSyntaxError))
    ]
    if parse_errors:
        for error in parse_errors:
            click.echo(str(error), err=True)
        raise SystemExit(1)
    transactions = [e for e in loaded if isinstance(e, data.Transaction)]
    balances: dict[str, list[data.Balance]] = {}
    for entry in loaded:
        if isinstance(entry, data.Balance):
            balances.setdefault(entry.account, []).append(entry)
    return transactions, balances


def _collect_new_entries(
    src: tuple[str, ...],
    qfx_importers: list,
    accounts: list[Account],
    seen: list[data.Directive],
) -> tuple[dict[str, list[data.Transaction]], list[tuple[str, int, int]]]:
    """Walk src, extract each identified file, dedup against seen.

    Returns (new entries per bean_account, per-file (name, new, duplicate)
    counts). seen is extended in place with everything extracted.
    """
    importer_to_account = {
        id(imp): acct for imp, acct in zip(qfx_importers, accounts, strict=False)
    }
    file_counts: list[tuple[str, int, int]] = []
    new_by_account: dict[str, list[data.Transaction]] = {}
    for filename in beangulp_utils.walk(list(src)):
        if os.path.getsize(filename) > beangulp_identify.FILE_TOO_LARGE_THRESHOLD:
            continue
        importer = beangulp_identify.identify(qfx_importers, filename)
        if importer is None:
            continue
        account = importer_to_account[id(importer)]
        extracted = beangulp_extract.extract_from_file(importer, filename, seen)
        importer.deduplicate(extracted, seen)
        fresh = [e for e in extracted if beangulp_extract.DUPLICATE not in e.meta]
        file_counts.append((os.path.basename(filename), len(fresh), len(extracted) - len(fresh)))
        seen.extend(extracted)
        if fresh:
            new_by_account.setdefault(account.bean_account, []).extend(fresh)
    return new_by_account, file_counts


def _plan_periods(
    account: Account,
    entries: list[data.Transaction],
    balances: list[data.Balance],
    root_journal: Path,
) -> list[Plan]:
    """Split one account's new entries into periods and resolve each splice."""
    if not account.section_name:
        raise PlanError(f"no section_name configured for {account.bean_account}; skipping")
    entries.sort(key=lambda e: e.date)
    balances = sorted(balances, key=lambda b: b.date)
    boundaries: list[dt.date] = []
    if len(balances) >= 3:
        anchor = sections.anchor_day([b.date for b in balances])
        if anchor is not None:
            boundaries = sections.predict_boundaries(
                balances[-1].date, anchor, max(e.date for e in entries)
            )
    if balances:
        periods = sections.split_by_period(entries, balances[-1].date, boundaries)
    else:
        periods = [sections.Period(start=entries[0].date, entries=entries, closing=None)]
    plans: list[Plan] = []
    for period in periods:
        if not period.entries:
            continue
        first = period.entries[0].date
        last_date = period.entries[-1].date
        header_prefix = f"*** {account.section_name} {first:%Y-%m}"
        if period.closing is not None:
            closing_balance = next(b for b in balances if b.date == period.closing)
            # A closed period's section lives in the file holding its closing assertion.
            target = Path(closing_balance.meta["filename"])
            target_existed = target.is_file()
            line = journal.resolve_closed_insertion(
                target.read_text(), closing_balance.meta["lineno"]
            )
            target_text = ""
        else:
            if balances:
                source_file = Path(balances[-1].meta["filename"])
            else:
                source_file = _derive_year_source(root_journal)
                if source_file is None:
                    raise PlanError(
                        f"cannot derive a yearly file for {account.bean_account}; "
                        "no balance assertions and no year-named include in the root journal"
                    )
            target = journal.resolve_year_file(source_file, first.year)
            after_line = None
            for balance in reversed(balances):
                if Path(balance.meta["filename"]) == target:
                    after_line = balance.meta["lineno"]
                    break
            target_existed = target.is_file()
            target_text = target.read_text() if target_existed else NEW_YEAR_FILE_HEADER
            line = journal.resolve_open_insertion(
                target_text, account.section_name, first, after_line
            )
        block_lines = journal.format_entries(period.entries).splitlines()
        if period.closing is None and not any(
            x.startswith(header_prefix) for x in target_text.splitlines()
        ):
            block_lines = [header_prefix, ""] + block_lines
        plans.append(
            Plan(
                target=target,
                target_existed=target_existed,
                line=line,
                block_lines=block_lines,
                period=period,
                header_prefix=header_prefix,
                first=first,
                last=last_date,
                boundaries=boundaries,
            )
        )
    return plans


def _render_plan(
    plans: list[Plan],
    file_counts: list[tuple[str, int, int]],
    recheck: list[str],
    created: list[Path],
    root_journal: Path,
    ledger_home: Path,
    src: tuple[str, ...],
) -> str:
    """The dry-run text: one line per period, per-file counts, re-checks."""
    out: list[str] = []
    for plan in plans:
        rel = _relative(ledger_home, plan.target)
        if not plan.target_existed:
            out.append(f"create {rel} and add include to {root_journal.name}")
        label = (
            f"closed before {plan.period.closing}"
            if plan.period.closing is not None
            else plan.header_prefix
        )
        rng = str(plan.first) if plan.first == plan.last else f"{plan.first}..{plan.last}"
        line = f"{rel}: {label} | {len(plan.period.entries)} entries | {rng}"
        if plan.boundaries:
            line += " | predicted boundaries: " + ", ".join(str(b) for b in plan.boundaries)
        out.append(line)
    for name, fresh, dupes in file_counts:
        out.append(f"{name}: {fresh} new, {dupes} duplicate")
    if not file_counts and not plans:
        out.append("no files identified in " + " ".join(src))
    for item in recheck:
        out.append(f"re-check balance assertion {item} after import")
    return "\n".join(out)


def _apply_plans(
    plans: list[Plan], created: list[Path], root_journal: Path, ledger_home: Path
) -> None:
    """Splice every plan into its target file, then add include lines for new files."""
    by_target: dict[Path, list[tuple[int, int, list[str]]]] = {}
    for seq, plan in enumerate(plans):
        by_target.setdefault(plan.target, []).append((plan.line, seq, plan.block_lines))
    for target, ops in by_target.items():
        text = target.read_text() if target.is_file() else NEW_YEAR_FILE_HEADER
        lines = text.splitlines()
        for line, _seq, block in sorted(ops, key=lambda o: (-o[0], -o[1])):
            lines[line:line] = block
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

    Dry run by default: prints the plan per statement period. Pass --write
    to apply it. Deduplicates against entries already in the ledger.
    """
    wrapper: IngestWrapper = ctx.obj
    ledger_home: Path = ctx.parent.params["ledger_home"]
    accounts: list[Account] = wrapper.accounts or []
    qfx_importers: list = wrapper.raw_importers or []
    root_journal = ledger_home / "ledger.beancount"

    try:
        transactions, balances_by_account = _load_journal(root_journal)
        seen: list[data.Directive] = list(transactions)
        new_by_account, file_counts = _collect_new_entries(src, qfx_importers, accounts, seen)
        plans: list[Plan] = []
        for account in accounts:
            entries = new_by_account.get(account.bean_account)
            if not entries:
                continue
            if not account.section_name:
                click.echo(
                    f"warning: no section_name configured for {account.bean_account}; "
                    "skipping account"
                )
                continue
            plans.extend(
                _plan_periods(
                    account,
                    entries,
                    balances_by_account.get(account.bean_account, []),
                    root_journal,
                )
            )
    except PlanError as error:
        click.echo(f"error: {error}", err=True)
        raise SystemExit(1) from None

    created: list[Path] = []
    for plan in plans:
        if not plan.target_existed and plan.target not in created:
            created.append(plan.target)
    recheck = [
        f"{plan.period.closing} in {_relative(ledger_home, plan.target)}"
        for plan in plans
        if plan.period.closing is not None
    ]
    click.echo(_render_plan(plans, file_counts, recheck, created, root_journal, ledger_home, src))
    if write:
        _apply_plans(plans, created, root_journal, ledger_home)


if __name__ == "__main__":
    main()
