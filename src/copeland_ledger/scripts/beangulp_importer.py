import datetime as dt
import os
import re
from dataclasses import dataclass
from pathlib import Path

import click
import yaml
from beancount.core import data
from beancount.parser import parser, printer
from beangulp import _archive, _extract, _identify, _importer
from beangulp import extract as beangulp_extract
from beangulp import identify as beangulp_identify
from beangulp import utils as beangulp_utils

from copeland_ledger.config import Account, Config
from copeland_ledger.importers.pdf_archive import PdfArchiver
from copeland_ledger.importers.qfx import QfxImporter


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


def _find_marker(texts: dict[Path, str], account: str) -> tuple[Path, int]:
    """File and line index of the account's one insert-entry marker."""
    pattern = re.compile(r'^\d{4}-\d{2}-\d{2} custom "fava-option" "insert-entry" "([^"]*)"')
    found = [
        (path, i)
        for path, text in texts.items()
        for i, line in enumerate(text.splitlines())
        if (m := pattern.match(line)) and m[1] == f"^{account}$"
    ]
    if len(found) != 1:
        raise click.ClickException(
            f'{account}: expected one insert-entry marker for "^{account}$", found {len(found)}'
        )
    return found[0]


def _cutoff(texts: dict[Path, str], account: str) -> dt.date:
    """First date not already covered by a balance assertion or an earlier import."""
    dates = [dt.date.min]
    imported = re.compile(rf"^; imported {re.escape(account)} through (\S+)$", re.MULTILINE)
    for text in texts.values():
        entries, _, _ = parser.parse_string(text)
        # An assertion applies at the start of its day, so that day is still new.
        dates += [e.date for e in entries if isinstance(e, data.Balance) and e.account == account]
        dates += [dt.date.fromisoformat(d) + dt.timedelta(days=1) for d in imported.findall(text)]
    return max(dates)


def _format_entries(entries: list) -> str:
    """Render new entries with beancount's printer, without importer metadata."""
    rendered = []
    for entry in entries:
        postings = [p._replace(meta=None) for p in entry.postings]
        rendered.append(printer.format_entry(entry._replace(meta={}, postings=postings)).strip())
    return "\n\n".join(rendered)


def _write_atomic(path: Path, text: str) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


@main.command("import")
@click.argument("src", nargs=-1, type=click.Path(exists=True))
@click.option("--write", is_flag=True, default=False, help="Apply the plan to the ledger files.")
@click.pass_context
def import_command(ctx: click.Context, src: tuple[str, ...], write: bool):
    """Insert new transactions above each account's insert-entry marker.

    Dry run by default. Entries already covered by a balance assertion or an
    earlier import are skipped.
    """
    accounts_dir: Path = ctx.parent.params["ledger_home"] / "accounts"
    texts = {
        path: path.read_text(encoding="utf-8")
        for path in sorted(accounts_dir.glob("*.beancount"))
        if not path.name.endswith(".prices.beancount")
    }
    importers: list = ctx.obj.raw_importers or []
    to_account = dict(zip(map(id, importers), ctx.obj.accounts or [], strict=True))

    statements = []
    for filename in beangulp_utils.walk(list(src)):
        if os.path.getsize(filename) > beangulp_identify.FILE_TOO_LARGE_THRESHOLD:
            continue
        importer = beangulp_identify.identify(importers, filename)
        if importer is None:
            continue
        entries = beangulp_extract.extract_from_file(importer, filename, [])
        if entries:
            entries.sort(key=lambda e: e.date)
            statements.append((os.path.basename(filename), to_account[id(importer)], entries))

    changed: set[Path] = set()
    # Oldest export first, so an overlapping newer one only adds what follows.
    for name, account, entries in sorted(statements, key=lambda s: s[2][0].date):
        if not account.section_name:
            click.echo(f"warning: {name}: no section_name for {account.bean_account}; skipped")
            continue
        cutoff = _cutoff(texts, account.bean_account)
        fresh = [e for e in entries if e.date >= cutoff]
        if len(fresh) < len(entries):
            click.echo(f"{name}: skipped {len(entries) - len(fresh)} entries before {cutoff}")
        if not fresh:
            continue
        target, at = _find_marker(texts, account.bean_account)
        first, final = fresh[0].date, fresh[-1].date
        if target.stem != str(final.year):
            raise click.ClickException(
                f"{name}: move the marker to {final.year}.beancount first; nothing written"
            )
        header = f"*** {account.section_name} {first:%Y-%m}"
        comment = f"; imported {account.bean_account} through {final}"
        block = f"{header}\n{comment}\n{_format_entries(fresh)}"
        lines = texts[target].splitlines()
        lines[at:at] = [*block.splitlines(), ""]
        texts[target] = "\n".join(lines) + "\n"
        changed.add(target)
        click.echo(f"{name}: {len(fresh)} entries -> {target.name}\n{block}")

    if write:
        for path in sorted(changed):
            _write_atomic(path, texts[path])


if __name__ == "__main__":
    main()
