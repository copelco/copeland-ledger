import re
from pathlib import Path

import pytest
import yaml
from beancount import loader

from copeland_ledger.config import Config
from copeland_ledger.reports.sanitized_portfolio import (
    assert_sanitized,
    build_portfolio,
    redaction_tokens,
    render_markdown,
)

FIXTURES = Path(__file__).parent / "fixtures"
LEDGER = FIXTURES / "synthetic_portfolio.beancount"
ACCOUNTS = FIXTURES / "portfolio_accounts.yaml"


def load_entries():
    entries, errors, _ = loader.load_file(str(LEDGER))
    assert not errors, errors
    return entries


def load_config():
    return Config.model_validate(yaml.safe_load(ACCOUNTS.read_text()))


def test_config_loads():
    config = load_config()
    assert config.base_currency == "USD"
    assert config.asset_classes == {
        "AAA": "us_stock_index",
        "BBB": "us_stock",
        "CCC": "us_stock_index",
        "DDD": "global_stock_index",
    }
    brokerage = next(a for a in config.accounts if a.bean_account == "Assets:Test:Brokerage")
    assert brokerage.tax_type == "taxable"
    assert brokerage.owner == "owner_1"
    roth = next(a for a in config.accounts if a.bean_account == "Assets:Test:Retirement:RothIRA")
    assert roth.owner == "owner_2"
    home = next(a for a in config.accounts if a.bean_account == "Assets:Test:Home")
    assert home.tax_type is None
    assert home.acctid_suffix is None


def test_report_covers_mapped_accounts_only():
    report, warnings = build_portfolio(load_entries(), load_config())
    assert [a.label for a in report.accounts] == [
        "taxable (owner_1)",
        "pretax_401k (owner_1)",
        "roth_ira (owner_2)",
    ]
    # The home account has no tax_type and must not appear.
    assert all("Home" not in a.label for a in report.accounts)


def test_account_without_tax_type_is_out_of_scope():
    config = load_config()
    roth = next(a for a in config.accounts if a.bean_account == "Assets:Test:Retirement:RothIRA")
    roth.tax_type = None
    report, _ = build_portfolio(load_entries(), config)
    # The unlabeled roth and its sub-accounts drop out of the report entirely.
    assert all(a.label != "roth_ira (owner_2)" for a in report.accounts)


def test_negative_balance_skipped_with_warning():
    report, warnings = build_portfolio(load_entries(), load_config())
    brokerage = next(a for a in report.accounts if a.label == "taxable (owner_1)")
    # The short position is skipped; the positive cash balance is kept.
    assert all(p.ticker != "EEE" for p in brokerage.positions)
    assert any(p.ticker == "USD" for p in brokerage.positions)
    assert any("Assets:Test:Brokerage:SHORT" in w for w in warnings)


def test_weights_sum_to_100():
    report, _ = build_portfolio(load_entries(), load_config())
    assert round(sum(a.weight_pct for a in report.accounts), 1) == 100.0


def test_valuation_uses_latest_prices():
    report, _ = build_portfolio(load_entries(), load_config())
    by_label = {a.label: a for a in report.accounts}
    # AAA 150 @ 60 = 9000, BBB 10 @ 150 = 1500, cash 10250, CCC 1000 @ 12 = 12000, DDD 100 @ 50 = 5000;
    # total 37750, negative short excluded.
    assert by_label["taxable (owner_1)"].weight_pct == 55.0
    assert by_label["pretax_401k (owner_1)"].weight_pct == 31.8
    assert by_label["roth_ira (owner_2)"].weight_pct == 13.2
    brokerage = by_label["taxable (owner_1)"]
    assert [p.weight_pct_of_total for p in brokerage.positions] == [23.8, 4.0, 27.2]
    assert [p.weight_pct_of_account for p in brokerage.positions] == [43.4, 7.2, 49.4]


def test_unrealized_gain_pct_only_for_taxable():
    report, _ = build_portfolio(load_entries(), load_config())
    by_label = {a.label: a for a in report.accounts}
    # AAA: two lots, cost 8750, value 9000 -> +2.9%; BBB: cost 2000, value 1500 -> -25.0%; cash: 0.0%.
    gains = {p.ticker: p.unrealized_gain_pct for p in by_label["taxable (owner_1)"].positions}
    assert gains == {"AAA": 2.9, "BBB": -25.0, "USD": 0.0}
    # Tax-advantaged accounts omit the gain column.
    for label in ("pretax_401k (owner_1)", "roth_ira (owner_2)"):
        assert all(p.unrealized_gain_pct is None for p in by_label[label].positions)


def test_asset_class_from_map():
    report, _ = build_portfolio(load_entries(), load_config())
    brokerage = next(a for a in report.accounts if a.label == "taxable (owner_1)")
    classes = {p.ticker: p.asset_class for p in brokerage.positions}
    assert classes == {"AAA": "us_stock_index", "BBB": "us_stock", "USD": "cash"}


def test_missing_price_fails_loudly():
    from beancount.core import data as d

    entries = [e for e in load_entries() if not (isinstance(e, d.Price) and e.currency == "BBB")]
    with pytest.raises(ValueError, match="BBB"):
        build_portfolio(entries, load_config())


def test_labels_are_derived_not_raw_prefixes():
    report, _ = build_portfolio(load_entries(), load_config())
    labels = {a.label for a in report.accounts}
    assert labels == {"taxable (owner_1)", "pretax_401k (owner_1)", "roth_ira (owner_2)"}
    # Raw account paths (with their institution segments) must never render.
    assert all(":" not in a.label and "Assets" not in a.label for a in report.accounts)


def test_merge_accounts_sharing_tax_type_and_owner():
    config = load_config()
    # Retag the 401k as a second taxable (owner_1) account in a different org.
    one = next(a for a in config.accounts if a.bean_account == "Assets:Test:Retirement:Pretax401k")
    one.tax_type = "taxable"
    one.org = "TestFund"
    report, _ = build_portfolio(load_entries(), config)
    by_label = {a.label: a for a in report.accounts}
    # One merged bucket: 20750 + 12000 = 32750 of 37750.
    assert len(report.accounts) == 2
    assert by_label["taxable (owner_1)"].weight_pct == 86.8
    assert [p.ticker for p in by_label["taxable (owner_1)"].positions] == [
        "AAA",
        "BBB",
        "CCC",
        "USD",
    ]
    # Per-real-account percentages and orgs survive the merge.
    ccc = by_label["taxable (owner_1)"].positions[2]
    assert ccc.weight_pct_of_account == 100.0
    assert ccc.org == "TestFund"
    aaa = by_label["taxable (owner_1)"].positions[0]
    assert aaa.weight_pct_of_account == 43.4
    assert aaa.org == "Test"


def _flat(text: str) -> str:
    """Collapse cell padding so structural checks ignore column width."""
    return re.sub(r" +\|", " |", text)


def test_org_column_optional():
    report, _ = build_portfolio(load_entries(), load_config())
    plain = render_markdown(report)
    assert "| org |" not in plain
    with_orgs = _flat(render_markdown(report, include_orgs=True))
    assert "| org |" in with_orgs
    assert "| Test |" in with_orgs


def test_unclassified_ticker_warns():
    config = load_config()
    del config.asset_classes["DDD"]
    report, warnings = build_portfolio(load_entries(), config)
    assert any("DDD" in w and "asset_classes" in w for w in warnings)
    roth = next(a for a in report.accounts if a.label == "roth_ira (owner_2)")
    assert roth.positions[0].asset_class is None


def test_render_markdown_deterministic_and_clean():
    report, _ = build_portfolio(load_entries(), load_config())
    first = render_markdown(report)
    second = render_markdown(report)
    assert first == second
    assert "55.0%" in first
    # Cash renders as "cash", never as a currency code.
    assert "cash" in first
    assert "USD" not in first
    # Raw account paths and their institution-like segments must not render.
    for raw in ("Assets:Test:Brokerage", "Brokerage", "Pretax401k", "RothIRA"):
        assert raw not in first
    # No dollar amounts or share counts: every numeric token is a percentage.
    assert "$" not in first


def test_render_markdown_asset_class_rollup():
    report, _ = build_portfolio(load_entries(), load_config())
    text = render_markdown(report)
    # us_stock_index: AAA 23.8% + CCC 31.8% = 55.6%; us_stock: BBB 4.0%; global 13.2%; cash 27.2%.
    assert "55.6%" in text
    assert "27.2%" in text
    assert "us_stock" in text


def test_render_markdown_single_positions_table():
    report, _ = build_portfolio(load_entries(), load_config())
    text = _flat(render_markdown(report))
    # One flat positions table with an account column, not one table per account.
    assert text.count("| ticker |") == 1
    assert text.count("### ") == 0
    assert "| account | ticker |" in text


def _tokens(entries):
    return redaction_tokens(entries, "USD")


def test_redaction_tokens():
    tokens = _tokens(load_entries())
    # Account segments minus generic words; tickers and generic words allowed.
    assert "Test" in tokens
    assert "AAA" not in tokens
    assert "Assets" not in tokens
    assert "USD" not in tokens


def test_assert_sanitized_rejects_currency_symbol():
    violations = assert_sanitized("total is $100.00", _tokens(load_entries()))
    assert any("currency" in v for v in violations)


def test_assert_sanitized_rejects_currency_code():
    violations = assert_sanitized("denominated in USD", _tokens(load_entries()))
    assert any("currency" in v for v in violations)


def test_assert_sanitized_rejects_account_segment():
    violations = assert_sanitized("holdings at Test Financial", _tokens(load_entries()))
    assert any("Test" in v for v in violations)


def test_assert_sanitized_rejects_bare_number():
    violations = assert_sanitized("150 shares of AAA", _tokens(load_entries()))
    assert any("number" in v for v in violations)


def test_assert_sanitized_allows_dedup_suffix():
    # Hyphenated dedup suffixes are identifiers, not share counts.
    violations = assert_sanitized("taxable (owner_1)-2 holds 100.0%", _tokens(load_entries()))
    assert violations == []


def test_assert_sanitized_passes_on_rendered_report():
    report, _ = build_portfolio(load_entries(), load_config())
    violations = assert_sanitized(render_markdown(report), _tokens(load_entries()))
    assert violations == []


def run_cli(home, *args):
    from click.testing import CliRunner

    from copeland_ledger.scripts.beangulp_importer import main

    return CliRunner().invoke(main, ["portfolio", *args], env={"LEDGER_HOME": str(home)})


def make_home(tmp_path):
    (tmp_path / "ledger.beancount").write_text(LEDGER.read_text())
    (tmp_path / "accounts.yaml").write_text(ACCOUNTS.read_text())
    return tmp_path


def test_cli_prints_report(tmp_path):
    result = run_cli(make_home(tmp_path))
    assert result.exit_code == 0, result.output
    assert "55.0%" in result.stdout
    assert "Brokerage" not in result.stdout
    # Org names are forbidden tokens; the default report is gated.
    assert " Test" not in result.stdout


def test_cli_output_has_no_debug_logging(tmp_path):
    result = run_cli(make_home(tmp_path))
    assert result.exit_code == 0, result.output
    # Report output is the deliverable: no importer init log lines in stdout.
    assert "Initialized" not in result.stdout
    assert "[debug" not in result.stdout


def test_cli_deterministic(tmp_path):
    home = make_home(tmp_path)
    first = run_cli(home)
    second = run_cli(home)
    assert first.stdout == second.stdout


def test_cli_orgs_flag(tmp_path):
    result = run_cli(make_home(tmp_path), "--orgs")
    assert result.exit_code == 0, result.output
    stdout = _flat(result.stdout)
    assert "| org |" in stdout
    assert "| Test |" in stdout


def test_cli_missing_base_currency_fails_cleanly(tmp_path):
    (tmp_path / "ledger.beancount").write_text(LEDGER.read_text())
    config_text = ACCOUNTS.read_text().replace("base_currency: USD\n\n", "")
    (tmp_path / "accounts.yaml").write_text(config_text)
    result = run_cli(tmp_path)
    assert result.exit_code != 0
    assert "base_currency" in result.output
