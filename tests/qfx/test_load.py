from decimal import Decimal

from click.testing import CliRunner

from copeland_ledger.models import InvestStatement, InvestType
from copeland_ledger.qfx.load import load
from copeland_ledger.scripts.beanpod import cli

# A synthetic investment QFX in the shape the investment path is built for:
# a SECLIST section (the only place ofxtools collects securities from) plus an
# INVSTMTRS statement with a reinvested dividend and a cash dividend.
INV_QFX = """\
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
<INVSTMTMSGSRSV1>
<INVSTMTTRNRS>
<TRNUID>0
<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<INVSTMTRS>
<DTASOF>20261201120000
<CURDEF>USD
<INVACCTFROM><BROKERID>VANGUARD</BROKERID><ACCTID>VGBRK11111</INVACCTFROM>
<INVTRANLIST><DTSTART>20261101120000<DTEND>20261201120000
<REINVEST>
<INVTRAN><FITID>VG-1<DTTRADE>20261115<DTSETTLE>20261115<MEMO>DV REINVEST</MEMO></INVTRAN>
<SECID><UNIQUEID>VUSFX</UNIQUEID><UNIQUEIDTYPE>COMMON</UNIQUEIDTYPE></SECID>
<INCOMETYPE>DIV</INCOMETYPE>
<TOTAL>210.00</TOTAL>
<SUBACCTSEC>CASH</SUBACCTSEC>
<SUBACCTFUND>CASH</SUBACCTFUND>
<UNITS>10.00</UNITS>
<UNITPRICE>21.00</UNITPRICE>
<COMMISSION>0.00</COMMISSION>
</REINVEST>
<INCOME>
<INVTRAN><FITID>VG-2<DTTRADE>20261130<DTSETTLE>20261130<MEMO>DIVIDEND PAYMENT</MEMO></INVTRAN>
<SECID><UNIQUEID>VUSFX</UNIQUEID><UNIQUEIDTYPE>COMMON</UNIQUEIDTYPE></SECID>
<INCOMETYPE>DIV</INCOMETYPE>
<TOTAL>75.00</TOTAL>
<SUBACCTSEC>CASH</SUBACCTSEC>
<SUBACCTFUND>CASH</SUBACCTFUND>
</INCOME>
</INVTRANLIST>
</INVSTMTRS>
</INVSTMTTRNRS>
</INVSTMTMSGSRSV1>
<SECLISTMSGSRSV1>
<SECLIST>
<MFINFO>
<SECINFO><SECID><UNIQUEID>VUSFX</UNIQUEID><UNIQUEIDTYPE>COMMON</UNIQUEIDTYPE></SECID><SECNAME>Vanguard US Total Market</SECNAME><TICKER>VUSFX</TICKER><UNITPRICE>21.00</UNITPRICE><DTASOF>20261201120000</DTASOF></SECINFO>
<MFTYPE>OPENEND</MFTYPE>
</MFINFO>
</SECLIST>
</SECLISTMSGSRSV1>
</OFX>
"""


def test_load_investment_qfx_end_to_end(tmp_path):
    path = tmp_path / "invest.qfx"
    path.write_text(INV_QFX)

    statement_list = load(path=path)

    assert len(statement_list.statements) == 1
    statement = statement_list.statements[0]
    assert isinstance(statement, InvestStatement)
    assert statement.acct_id == "VGBRK11111"
    assert statement.broker == "VANGUARD"
    assert statement.currency == "USD"

    # Securities come from the SECLIST section, keyed by unique id.
    assert len(statement.securities) == 1
    security = next(iter(statement.securities.values()))
    assert security.ticker == "VUSFX"
    assert security.unit_price == Decimal("21.00")

    # Two transactions, sorted by date: the reinvestment, then the cash dividend.
    assert len(statement.transactions) == 2
    reinvest, dividend = statement.transactions
    assert reinvest.type == InvestType.DIVIDEND
    assert reinvest.ticker == "VUSFX"
    assert reinvest.units == Decimal("10.00")
    assert reinvest.unit_price == Decimal("21.00")
    assert reinvest.amount == Decimal("210.00")
    assert dividend.type == InvestType.DIVIDEND
    assert dividend.units is None
    assert dividend.amount == Decimal("75.00")


def test_bean_pod_preview_parses_investment_qfx(tmp_path):
    (tmp_path / "downloads").mkdir()
    (tmp_path / "downloads" / "invest.qfx").write_text(INV_QFX)

    result = CliRunner().invoke(cli, ["preview", "--home", str(tmp_path), "invest.qfx"])

    assert result.exit_code == 0, result.output
    assert "DV REINVEST" in result.output
    assert "DIVIDEND PAYMENT" in result.output


# A bank QFX whose BANKTRANLIST has no STMTTRN entries: an empty statement.
EMPTY_BANK_QFX = """\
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
<BANKSTMTTRNRS>
<TRNUID>0
<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<BANKSTMTRS>
<BSACCTFROM><BANKID>TESTBANK</BANKID><ACCTID>TEST1234</ACCTID></BSACCTFROM>
<BANKTRANLIST><DTSTART>20261101120000<DTEND>20261201120000</BANKTRANLIST>
<CURDEF>USD
<BALAMT>0.00
</BANKSTMTRS>
</BANKSTMTTRNRS>
</BANKMSGSRSV1>
</OFX>
"""


def test_bean_pod_preview_empty_statement(tmp_path):
    (tmp_path / "downloads").mkdir()
    (tmp_path / "downloads" / "bank.qfx").write_text(EMPTY_BANK_QFX)

    result = CliRunner().invoke(cli, ["preview", "--home", str(tmp_path), "bank.qfx"])

    # Empty statements are rejected at load time, before any frame is built.
    assert result.exit_code != 0
    assert isinstance(result.exception, NotImplementedError)
    assert "not yet supported" in str(result.exception)
