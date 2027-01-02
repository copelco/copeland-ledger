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


def test_portfolio_only_account_is_skipped_by_importers(tmp_path, monkeypatch):
    # An account without acctid_suffix is portfolio-only: no importer is built for it.
    home = make_ledger_home(tmp_path)
    (home / "accounts.yaml").write_text(
        ACCOUNTS_YAML + "  - bean_account: Assets:US:Test:Roth\n    tax_type: roth_ira\n"
    )
    monkeypatch.setenv("LEDGER_HOME", str(home))
    result = CliRunner().invoke(main, ["identify"])
    assert result.exit_code == 0, result.output


def test_missing_ledger_home_fails_cleanly(tmp_path, monkeypatch):
    monkeypatch.delenv("LEDGER_HOME", raising=False)
    result = CliRunner().invoke(main, ["identify"])
    assert result.exit_code != 0
    assert "LEDGER_HOME" in result.output


MARKER = '2000-01-01 custom "fava-option" "insert-entry" "^Assets:US:TestBank:Checking$"\n'
CLOSING = "2026-12-06 balance Assets:US:TestBank:Checking  100 USD\n"


def run_import(home, monkeypatch, *args, qfx=QFX):
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "test.qfx").write_text(qfx)
    return CliRunner().invoke(main, ["import", *args])


def ledger_text(home):
    return (home / "accounts/2026.beancount").read_text()


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path, accounts_file=DEFAULT_ACCOUNTS + MARKER)
    result = run_import(home, monkeypatch)
    assert result.exit_code == 0, result.output
    assert "*** Test Checking 2026-11" in result.output
    assert ledger_text(home) == DEFAULT_ACCOUNTS + MARKER


def test_inserts_above_marker_and_rerun_is_noop(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path, accounts_file=DEFAULT_ACCOUNTS + MARKER)
    assert run_import(home, monkeypatch, "--write").exit_code == 0
    first = ledger_text(home)
    assert first.index('"MEMO ONE"') < first.index('"MEMO THREE"') < first.index(MARKER)
    # A blank line separates the new section from the preceding content
    assert "*** Test Checking 2026-10-\n\n*** Test Checking 2026-11" in first
    again = run_import(home, monkeypatch, "--write")
    assert "skipped=3" in again.output
    assert ledger_text(home) == first


def test_skips_entries_before_last_assertion(tmp_path, monkeypatch):
    accounts = DEFAULT_ACCOUNTS + "2026-11-20 balance Assets:US:TestBank:Checking  1 USD\n" + MARKER
    home = make_ledger_home(tmp_path, accounts_file=accounts)
    result = run_import(home, monkeypatch, "--write")
    assert "skipped=1" in result.output
    text = ledger_text(home)
    assert "2026-11-02" not in text
    assert '2026-11-20 * "MEMO TWO"' in text


def test_overlapping_export_adds_only_newer(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path, accounts_file=DEFAULT_ACCOUNTS + MARKER)
    older = "\n".join(ln for ln in QFX.splitlines() if "MEMO THREE" not in ln)
    assert run_import(home, monkeypatch, "--write", qfx=older).exit_code == 0
    assert run_import(home, monkeypatch, "--write").exit_code == 0
    text = ledger_text(home)
    assert text.count('"MEMO TWO"') == 1
    assert text.count('"MEMO THREE"') == 1


def test_missing_marker_writes_nothing(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path)
    result = run_import(home, monkeypatch, "--write")
    assert result.exit_code == 1
    assert "insert-entry marker" in result.output
    assert ledger_text(home) == DEFAULT_ACCOUNTS


def test_new_year_needs_marker_moved(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path, accounts_file=DEFAULT_ACCOUNTS + MARKER)
    result = run_import(home, monkeypatch, "--write", qfx=QFX_2027)
    assert result.exit_code == 1
    assert "move the marker" in result.output


# --- balance assertions ---

LIABILITY_YAML = """
accounts:
  - bean_account: Liabilities:US:TestBank:Card
    org: TestBank
    acctid_suffix: "2222"
    section_name: Test Card
"""

QFX_CARD = QFX.replace("<ACCTID>TEST1231111", "<ACCTID>TEST1232222").replace(
    "<BALAMT>100.00", "<BALAMT>-100.00"
)

LIABILITY_ACCOUNTS = (
    "*** Test Card 2026-10-\n"
    '2000-01-01 custom "fava-option" "insert-entry" "^Liabilities:US:TestBank:Card$"\n'
)


def test_insert_writes_balance_assertion(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path, accounts_file=DEFAULT_ACCOUNTS + MARKER)
    assert run_import(home, monkeypatch, "--write").exit_code == 0
    lines = ledger_text(home).splitlines()
    bal_line = "2026-12-01 balance Assets:US:TestBank:Checking  100.00 USD"
    entry = next(i for i, ln in enumerate(lines) if ln.startswith("2026-12-01 *"))
    bal = lines.index(bal_line)
    marker = lines.index(MARKER.strip())
    assert entry < bal < marker
    # A blank line separates the assertion from the last entry
    assert lines[bal - 1] == ""


def test_insert_writes_negative_assertion_for_liability(tmp_path, monkeypatch):
    home = make_ledger_home(tmp_path, accounts_file=LIABILITY_ACCOUNTS)
    (home / "accounts.yaml").write_text(LIABILITY_YAML)
    monkeypatch.setenv("LEDGER_HOME", str(home))
    (home / "downloads" / "test.qfx").write_text(QFX_CARD)
    result = CliRunner().invoke(main, ["import", "--write"])
    assert result.exit_code == 0, result.output
    assert "2026-12-01 balance Liabilities:US:TestBank:Card  -100.00 USD" in ledger_text(home)
