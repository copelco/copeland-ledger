import datetime as dt
from dataclasses import dataclass
from pathlib import Path

import click
import polars as pl
import structlog
import yaml
from beangulp import _archive, _extract, _identify, _importer

from copeland_ledger.config import Account, Config
from copeland_ledger.importers.pdf_archive import PdfArchiver
from copeland_ledger.importers.qfx import QfxImporter
from copeland_ledger.ledger_import import (
    Ledger,
    LedgerError,
    Statement,
    read_statements,
)
from copeland_ledger.reports.common import load_ledger
from copeland_ledger.reports.sanitized_portfolio import (
    assert_sanitized,
    build_portfolio,
    redaction_tokens,
    render_markdown,
)
from copeland_ledger.reports.stale_accounts import staleness_report, to_frame

logger = structlog.get_logger(__file__)


@dataclass
class IngestWrapper:
    importers: list
    hooks: list | None = None
    accounts: list[Account] | None = None
    raw_importers: list | None = None
    config: Config | None = None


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
    # Importers are built only for ingest subcommands (their constructors log to
    # stdout). Accounts without an acctid_suffix are portfolio-only and get none.
    importable = [account for account in accounts if account.acctid_suffix is not None]
    if ctx.invoked_subcommand in ("identify", "extract", "archive", "import"):
        qfx_importers = [
            QfxImporter(
                bean_account=account.bean_account,
                org=account.org,
                acctid_suffix=account.acctid_suffix,
            )
            for account in importable
        ]
        pdf_archivers = [PdfArchiver(config=account) for account in importable]
        raw_importers = qfx_importers + pdf_archivers
        importers = [_importer(i) for i in raw_importers]
    else:
        qfx_importers = []
        importers = []
    ctx.obj = IngestWrapper(
        importers=importers,
        hooks=[],
        accounts=accounts,
        raw_importers=qfx_importers,
        config=ledger_config,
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


@main.command("portfolio")
@click.option(
    "--orgs",
    is_flag=True,
    help="Include institution (org) names; disables the redaction gate — output is not sanitized.",
)
@click.pass_context
def portfolio_command(ctx: click.Context, orgs: bool):
    """Print a sanitized (percentage-only) investment portfolio summary.

    Reads the ledger and accounts.yaml under <ledger-home>. Accounts with a
    tax_type are investment accounts. The rendered report is redaction-checked
    before printing. On any violation nothing is written to stdout and the
    command exits non-zero.
    """
    ledger_home: Path = ctx.parent.params["ledger_home"]
    config: Config = ctx.obj.config
    if config.base_currency is None:
        raise click.ClickException("base_currency is not set in accounts.yaml")
    entries, errors, _options = load_ledger(ledger_home / "ledger.beancount")
    if errors:
        click.echo(
            f"{len(errors)} ledger validation error(s) ignored; see bean-check",
            err=True,
        )
    try:
        report, warnings = build_portfolio(entries, config)
    except ValueError as e:
        raise click.ClickException(str(e)) from None
    for warning in warnings:
        click.echo(f"warning: {warning}", err=True)
    text = render_markdown(report, include_orgs=orgs)
    if not orgs:
        violations = assert_sanitized(text, redaction_tokens(entries, config.base_currency))
        if violations:
            for violation in violations:
                click.echo(f"redaction violation: {violation}", err=True)
            raise click.ClickException("refusing to print unsanitized report")
    click.echo(text)


@main.command("stale")
@click.pass_context
def stale_command(ctx: click.Context):
    """Report how stale each statement account is, most stale first.

    Reads the ledger under <ledger-home> and the statement accounts from the
    config. Ledger validation errors are tolerated and counted to stderr.
    """
    ledger_home: Path = ctx.parent.params["ledger_home"]
    accounts: list[Account] = ctx.obj.accounts
    for account in accounts:
        if account.cadence is not None and account.cadence.lower() not in (
            "monthly",
            "quarterly",
        ):
            click.echo(
                f"warning: unknown cadence {account.cadence!r} for {account.bean_account}; using monthly",
                err=True,
            )
    entries, errors, _options = load_ledger(ledger_home / "ledger.beancount")
    if errors:
        click.echo(
            f"{len(errors)} ledger validation error(s) ignored; see bean-check",
            err=True,
        )
    report = staleness_report(entries, accounts, dt.date.today())
    with pl.Config(
        tbl_formatting="UTF8_FULL_CONDENSED",
        tbl_hide_dataframe_shape=True,
        tbl_hide_column_data_types=True,
        tbl_hide_dtype_separator=True,
        tbl_width_chars=10_000,
        tbl_rows=10_000,
        fmt_str_lengths=1000,
    ):
        click.echo(str(to_frame(report)))


@main.command("import")
@click.argument("src", nargs=-1, type=click.Path(exists=True))
@click.option("--write", is_flag=True, default=False, help="Apply the plan to the ledger files.")
@click.pass_context
def import_command(ctx: click.Context, src: tuple[str, ...], write: bool):
    """Insert new transactions above each account's insert-entry marker.

    Dry run by default. Entries already covered by a balance assertion or an
    earlier import are skipped.
    """
    ledger = Ledger(ctx.parent.params["ledger_home"] / "accounts")
    for statement in read_statements(src, ctx.obj.raw_importers, ctx.obj.accounts):
        _add_statement(ledger, statement)
    if write:
        ledger.save()


def _add_statement(ledger: Ledger, statement: Statement) -> None:
    """Add one statement to the ledger and report what happened."""
    name, account = statement.name, statement.account
    cutoff = ledger.cutoff(account.bean_account)
    fresh = [e for e in statement.entries if e.date >= cutoff]
    skipped = len(statement.entries) - len(fresh)
    if skipped:
        logger.info(
            "Skipped entries already covered",
            file=name,
            skipped=skipped,
            cutoff=str(cutoff),
        )
    if not fresh:
        return

    try:
        path, section = ledger.insert(account, fresh, statement.balance)
    except LedgerError as error:
        raise click.ClickException(f"{name}: {error}; nothing written") from error
    logger.info("Entries queued for insert", file=name, entries=len(fresh), target=path.name)
    click.echo(section)


if __name__ == "__main__":
    main()
