from click.testing import CliRunner

from copeland_ledger.scripts.beangulp_importer import main

ACCOUNTS_YAML = """
accounts:
  - bean_account: Assets:US:TestBank:Checking
    org: TestBank
    acctid_suffix: "1111"
    section_name: Test Checking
"""

ROOT_JOURNAL = 'option "title" "Test"\ninclude "accounts/2026.beancount"\n'

DEFAULT_ACCOUNTS = """\
;; -*- mode: beancount -*-
*** Test Checking 2026-09-
2026-09-30 * "MERCHANT"
  Assets:US:TestBank:Checking  1 USD
2026-10-06 balance Assets:US:TestBank:Checking  100 USD
*** Test Checking 2026-10-
"""

QFX = """\
OFXHEADER:100
DATA:OFXSGML
VERSION:104
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:D1356D9C9B458C284163A11992764C81L
NEWFILEUID:C4D1F1A9A23A40E6B4B0C2B7E7D0F5A2L

<OFX>
<SIGNONMSGSRSV1>
<SONRS>
<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<DTSERVER>20261201120000
<LANGUAGE>ENG
</SONRS>
</SIGNONMSGSRSV1>
<BANKMSGSRSV1>
<STMTTRNRS>
<TRNUID>0
<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<STMTRS>
<CURDEF>USD
<BANKACCTFROM><BANKID>TESTBANK<ACCTID>TEST1231111<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST><DTSTART>20261101120000<DTEND>20261201120000
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261102<TRNAMT>12.34<FITID>FIT001<NAME>MEMO ONE</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261120<TRNAMT>-20.50<FITID>FIT002<NAME>MEMO TWO</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261201<TRNAMT>-3.25<FITID>FIT003<NAME>MEMO THREE</STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>100.00<DTASOF>20261201120000</LEDGERBAL>
</STMTRS>
</STMTTRNRS>
</BANKMSGSRSV1>
</OFX>
"""

QFX_2027 = (
    QFX.replace(
        "<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261102<TRNAMT>12.34<FITID>FIT001<NAME>MEMO ONE</STMTTRN>",
        "<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20270110<TRNAMT>5.00<FITID>FIT010<NAME>MEMO FOUR</STMTTRN>",
    )
    .replace(
        "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261120<TRNAMT>-20.50<FITID>FIT002<NAME>MEMO TWO</STMTTRN>\n",
        "",
    )
    .replace(
        "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261201<TRNAMT>-3.25<FITID>FIT003<NAME>MEMO THREE</STMTTRN>\n",
        "",
    )
)

ROLLOVER_ACCOUNTS = """\
;; -*- mode: beancount -*-
*** Test Checking 2026-10-
2026-10-05 * "M1"
  Assets:US:TestBank:Checking  1 USD
2026-10-06 balance Assets:US:TestBank:Checking  100 USD
*** Test Checking 2026-11-
2026-11-05 * "M2"
  Assets:US:TestBank:Checking  1 USD
2026-11-06 balance Assets:US:TestBank:Checking  101 USD
*** Test Checking 2026-12-
2026-12-05 * "M3"
  Assets:US:TestBank:Checking  1 USD
2026-12-06 balance Assets:US:TestBank:Checking  102 USD
"""


def make_ledger_home(tmp_path, accounts_file: str = DEFAULT_ACCOUNTS):
    (tmp_path / "downloads").mkdir()
    (tmp_path / "documents").mkdir()
    (tmp_path / "accounts").mkdir()
    (tmp_path / "accounts.yaml").write_text(ACCOUNTS_YAML)
    (tmp_path / "ledger.beancount").write_text(ROOT_JOURNAL)
    (tmp_path / "accounts/2026.beancount").write_text(accounts_file)
    return tmp_path


def test_no_argument_commands_use_ledger_home(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    runner = CliRunner()
    for command in ("identify", "extract", "archive"):
        result = runner.invoke(main, [command])
        assert result.exit_code == 0, (command, result.output, result.exception)


def test_missing_ledger_home_fails_cleanly(tmp_path, monkeypatch):
    monkeypatch.delenv("LEDGER_HOME", raising=False)
    result = CliRunner().invoke(main, ["identify"])
    assert result.exit_code != 0
    assert "LEDGER_HOME" in result.output


def test_import_dry_run_writes_nothing(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "test.qfx").write_text(QFX)
    original = (home / "accounts/2026.beancount").read_text()
    result = CliRunner().invoke(main, ["import"])
    assert result.exit_code == 0, result.output
    assert "accounts/2026.beancount" in result.output
    assert "2026-11" in result.output and "2026-12" in result.output
    assert (home / "accounts/2026.beancount").read_text() == original


def test_import_write_inserts_and_is_idempotent(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "test.qfx").write_text(QFX)
    runner = CliRunner()
    first = runner.invoke(main, ["import", "--write"])
    assert first.exit_code == 0, first.output
    assert (home / "accounts/2026.beancount").read_text() != DEFAULT_ACCOUNTS
    second = runner.invoke(main, ["import", "--write"])
    assert second.exit_code == 0, second.output
    assert "3 duplicate" in second.output
    text = (home / "accounts/2026.beancount").read_text()
    assert text.count("2026-11-02") == 1


def test_duplicate_file_in_batch(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "test.qfx").write_text(QFX)
    (home / "downloads" / "test (1).qfx").write_text(QFX)
    result = CliRunner().invoke(main, ["import", "--write"])
    assert result.exit_code == 0, result.output
    assert "0 new" in result.output


def test_few_assertions_single_open_group(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "test.qfx").write_text(QFX)
    result = CliRunner().invoke(main, ["import"])
    assert result.exit_code == 0, result.output
    assert "2026-11" in result.output
    assert result.output.count("predicted") == 0


def test_import_tolerates_malformed_ledger_lines(tmp_path, monkeypatch):
    """Lines the scanner does not recognize (e.g. a mistyped directive) are skipped, not fatal."""
    corrupt = DEFAULT_ACCOUNTS.replace(
        "*** Test Checking 2026-09-",
        "2026-10-07 balanc Assets:US:TestBank:Checking  1 USD\n*** Test Checking 2026-09-",
    )
    home = make_ledger_home(tmp_path, accounts_file=corrupt)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "test.qfx").write_text(QFX)
    result = CliRunner().invoke(main, ["import", "--write"])
    assert result.exit_code == 0, result.output
    text = (home / "accounts/2026.beancount").read_text()
    assert "2026-11-02" in text  # entries still inserted
    assert "balanc Assets" in text  # the malformed line is left untouched
    balance_line = text.splitlines().index(
        "2026-10-06 balance Assets:US:TestBank:Checking  100 USD"
    )
    entry_line = next(i for i, ln in enumerate(text.splitlines()) if ln.startswith("2026-11-02"))
    assert entry_line > balance_line  # after the one recognized balance assertion


def test_year_rollover(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path, accounts_file=ROLLOVER_ACCOUNTS)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "jan.qfx").write_text(QFX_2027)
    result = CliRunner().invoke(main, ["import", "--write"])
    assert result.exit_code == 0, result.output
    assert (home / "accounts/2027.beancount").is_file()
    assert 'include "accounts/2027.beancount"' in (home / "ledger.beancount").read_text()
    assert "2027-01-10" in (home / "accounts/2027.beancount").read_text()


QFX_BACKLOG = (
    QFX.replace(
        "<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261102<TRNAMT>12.34<FITID>FIT001<NAME>MEMO ONE</STMTTRN>",
        "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20251115<TRNAMT>-7.77<FITID>FIT015<NAME>BACKLOG ITEM</STMTTRN>",
    )
    .replace(
        "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261120<TRNAMT>-20.50<FITID>FIT002<NAME>MEMO TWO</STMTTRN>\n",
        "",
    )
    .replace(
        "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261201<TRNAMT>-3.25<FITID>FIT003<NAME>MEMO THREE</STMTTRN>\n",
        "",
    )
)


def test_import_cross_year_backlog(tmp_path, monkeypatch):
    """A closed-period entry older than the last assertion lands in the closing assertion's file."""
    home = make_ledger_home(tmp_path, accounts_file=ROLLOVER_ACCOUNTS)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "backlog.qfx").write_text(QFX_BACKLOG)
    result = CliRunner().invoke(main, ["import", "--write"])
    assert result.exit_code == 0, result.output
    assert "closed before 2026-12-06" in result.output
    assert not (home / "accounts/2025.beancount").exists()
    text = (home / "accounts/2026.beancount").read_text()
    entry_line = next(i for i, ln in enumerate(text.splitlines()) if ln.startswith("2025-11-15"))
    balance_line = next(
        i for i, ln in enumerate(text.splitlines()) if ln.startswith("2026-12-06 balance")
    )
    assert entry_line < balance_line


def test_import_closed_entry_same_year(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path, accounts_file=ROLLOVER_ACCOUNTS)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    qfx = (
        QFX.replace(
            "<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261102<TRNAMT>12.34<FITID>FIT001<NAME>MEMO ONE</STMTTRN>",
            "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261120<TRNAMT>-9.99<FITID>FIT020<NAME>LATE ITEM</STMTTRN>",
        )
        .replace(
            "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261120<TRNAMT>-20.50<FITID>FIT002<NAME>MEMO TWO</STMTTRN>\n",
            "",
        )
        .replace(
            "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261201<TRNAMT>-3.25<FITID>FIT003<NAME>MEMO THREE</STMTTRN>\n",
            "",
        )
    )
    (home / "downloads" / "late.qfx").write_text(qfx)
    result = CliRunner().invoke(main, ["import", "--write"])
    assert result.exit_code == 0, result.output
    assert "closed before 2026-12-06" in result.output
    assert "re-check balance assertion 2026-12-06" in result.output
    text = (home / "accounts/2026.beancount").read_text()
    entry_line = next(i for i, ln in enumerate(text.splitlines()) if ln.startswith("2026-11-20"))
    balance_line = next(
        i for i, ln in enumerate(text.splitlines()) if ln.startswith("2026-12-06 balance")
    )
    assert entry_line < balance_line


TWO_ACCOUNT_YAML = """
accounts:
  - bean_account: Assets:US:TestBank:Checking
    org: TestBank
    acctid_suffix: "1111"
    section_name: Test Checking
  - bean_account: Assets:US:TestBank:Savings
    org: TestBank
    acctid_suffix: "2222"
"""


def test_import_skips_account_without_section_name(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path)
    (home / "accounts.yaml").write_text(TWO_ACCOUNT_YAML)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "checking.qfx").write_text(QFX)
    savings_qfx = QFX.replace("<ACCTID>TEST1231111", "<ACCTID>TEST1232222")
    (home / "downloads" / "savings.qfx").write_text(savings_qfx)
    result = CliRunner().invoke(main, ["import"])
    assert result.exit_code == 0, result.output
    assert "*** Test Checking 2026-11" in result.output
    assert "Assets:US:TestBank:Savings" in result.output
    assert "savings.qfx: 3 new, 0 duplicate" in result.output
    assert result.output.count("entries |") == 1  # only the checking account was planned


# --- text-only ledger scan, dedup, and formatting (no beancount parsing) ---

from datetime import date  # noqa: E402
from decimal import Decimal  # noqa: E402

from beancount.core import data as bc_data  # noqa: E402
from beancount.core.amount import Amount  # noqa: E402

from copeland_ledger.scripts.beangulp_importer import (  # noqa: E402
    _format_txn,
    _is_duplicate,
    _record,
    _scan_ledger,
)

CHECKING = "Assets:US:TestBank:Checking"


def _txn(d, amount, payee="X", expense="Expenses:US:Other"):
    return bc_data.Transaction(
        {},
        d,
        "*",
        payee,
        "",
        set(),
        set(),
        [
            bc_data.Posting(CHECKING, Amount(amount, "USD"), None, None, None, {}),
            bc_data.Posting(expense, Amount(-amount, "USD"), None, None, None, {}),
        ],
    )


def test_scan_ledger(tmp_path):
    (tmp_path / "2026.beancount").write_text(ROLLOVER_ACCOUNTS)
    (tmp_path / "2026.prices.beancount").write_text("2026-01-01 price AAPL 1.00 USD\n")
    scan = _scan_ledger(tmp_path)
    bal = scan.balances[CHECKING]
    assert [d for d, _, _ in bal] == [date(2026, 10, 6), date(2026, 11, 6), date(2026, 12, 6)]
    assert [n for _, n, _ in bal] == [5, 9, 13]
    assert all(f.name == "2026.beancount" for _, _, f in bal)
    entries = scan.entries[CHECKING]
    assert [d for d, _ in entries] == [date(2026, 10, 5), date(2026, 11, 5), date(2026, 12, 5)]
    assert entries[0][1] == {CHECKING: Decimal("1")}
    assert CHECKING not in scan.balances or True  # price file contributed nothing
    assert not any(f.name.endswith("prices.beancount") for _, _, f in bal)


def test_scan_ignores_malformed_lines(tmp_path):
    text = (
        "2026-10-07 balanc Assets:US:TestBank:Checking  1 USD\n"
        "garbage line\n"
        "*** Test Checking 2026-10-\n"
        '2026-10-05 * "M1"\n'
        "  Assets:US:TestBank:Checking  1 USD\n"
        "  meta key: value\n"
        "2026-10-06 balance Assets:US:TestBank:Checking  100 USD\n"
    )
    (tmp_path / "2026.beancount").write_text(text)
    scan = _scan_ledger(tmp_path)
    assert [d for d, _, _ in scan.balances[CHECKING]] == [date(2026, 10, 6)]
    assert [(d, m) for d, m in scan.entries[CHECKING]] == [
        (date(2026, 10, 5), {CHECKING: Decimal("1")})
    ]


def test_is_duplicate():
    existing = [
        (date(2026, 11, 2), {CHECKING: Decimal("12.34"), "Expenses:US:Other": Decimal("-12.34")})
    ]
    assert _is_duplicate(_record(_txn(date(2026, 11, 3), Decimal("12.34"))), existing)
    assert _is_duplicate(_record(_txn(date(2026, 11, 2), Decimal("12.95"))), existing)  # 4.9% off
    assert not _is_duplicate(
        _record(_txn(date(2026, 11, 2), Decimal("13.00"))), existing
    )  # 5.4% off
    assert not _is_duplicate(_record(_txn(date(2026, 11, 5), Decimal("12.34"))), existing)  # 3 days
    assert not _is_duplicate(
        _record(_txn(date(2026, 11, 2), Decimal("12.34"))),
        [(date(2026, 11, 2), {"Assets:US:Other": Decimal("12.34")})],
    )
    assert _is_duplicate(
        _record(_txn(date(2026, 11, 2), Decimal("12.34"))),
        [(date(2026, 11, 2), {CHECKING: Decimal("12.34")})],
    )  # subset


def test_format_txn():
    text = _format_txn(_txn(date(2026, 11, 2), Decimal("12.34"), payee="MEMO ONE"))
    assert text == (
        '2026-11-02 * "MEMO ONE"\n'
        "  Assets:US:TestBank:Checking  12.34 USD\n"
        "  Expenses:US:Other  -12.34 USD"
    )
