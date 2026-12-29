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


def test_journal_parse_error_writes_nothing(tmp_path, monkeypatch):
    corrupt = DEFAULT_ACCOUNTS.replace(
        "*** Test Checking 2026-09-",
        "2026-10-07 balanc Assets:US:TestBank:Checking  1 USD\n*** Test Checking 2026-09-",
    )
    home = make_ledger_home(tmp_path, accounts_file=corrupt)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "test.qfx").write_text(QFX)
    result = CliRunner().invoke(main, ["import", "--write"])
    assert result.exit_code != 0
    assert (home / "accounts/2026.beancount").read_text() == corrupt
    assert not (home / "accounts/2027.beancount").exists()


def test_year_rollover(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path, accounts_file=ROLLOVER_ACCOUNTS)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "jan.qfx").write_text(QFX_2027)
    result = CliRunner().invoke(main, ["import", "--write"])
    assert result.exit_code == 0, result.output
    assert (home / "accounts/2027.beancount").is_file()
    assert 'include "accounts/2027.beancount"' in (home / "ledger.beancount").read_text()
    assert "2027-01-10" in (home / "accounts/2027.beancount").read_text()
