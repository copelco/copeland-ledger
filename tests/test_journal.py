import datetime as dt
from decimal import Decimal

from beancount.core import data

from copeland_ledger import journal

# 1: *** Test Checking 2026-09-
# 2: entry
# 3: posting
# 4: 2026-10-06 balance line
# 5: *** Test Checking 2026-10-   (empty stub)
# 6: *** Test Checking 2026-11-   (empty section)
# 7: ** Next Account
TEXT = """\
*** Test Checking 2026-09-
2026-09-30 * "MERCHANT"
  Assets:Test:Checking  1 USD
2026-10-06 balance Assets:Test:Checking  100 USD
*** Test Checking 2026-10-
*** Test Checking 2026-11-
** Next Account
"""


def txn(date, amount):
    posting = data.Posting(
        account="Assets:Test:Checking",
        units=data.Amount(Decimal(str(amount)), "USD"),
        cost=None,
        price=None,
        flag=None,
        meta={"filename": "downloads/test.qfx", "lineno": 10},
    )
    return data.Transaction(
        meta={"filename": "downloads/test.qfx", "lineno": 9},
        date=date,
        flag="*",
        payee="",
        narration="",
        tags=frozenset(),
        links=frozenset(),
        postings=[posting],
    )


def test_resolve_exact_header():
    line = journal.resolve_open_insertion(TEXT, "Test Checking", dt.date(2026, 11, 6), after_line=4)
    assert TEXT.splitlines()[line - 1].startswith("*** Test Checking 2026-11")


def test_resolve_adopts_stub():
    line = journal.resolve_open_insertion(TEXT, "Test Checking", dt.date(2026, 10, 6), after_line=4)
    assert TEXT.splitlines()[line - 1].startswith("*** Test Checking 2026-10-")


def test_resolve_creates_after_last_assertion():
    line = journal.resolve_open_insertion(TEXT, "Test Checking", dt.date(2026, 12, 6), after_line=4)
    assert line == 5


def test_insert_entries_strips_meta_and_sorts():
    text = journal.insert_entries(
        TEXT, 4, [txn(dt.date(2026, 11, 8), 2), txn(dt.date(2026, 11, 2), 1)]
    )
    assert "filename" not in text
    lines = text.splitlines()
    first = next(i for i, ln in enumerate(lines) if ln.startswith("2026-11-02 *"))
    second = next(i for i, ln in enumerate(lines) if ln.startswith("2026-11-08 *"))
    assert first < second


def test_resolve_closed_insertion_before_assertion():
    line = journal.resolve_closed_insertion(TEXT, 4)
    assert line == 3  # immediately before the 2026-10-06 balance line


def test_resolve_year_file_replaces_year():
    from pathlib import Path

    assert journal.resolve_year_file(Path("accounts/2026.beancount"), 2027) == Path(
        "accounts/2027.beancount"
    )


def test_resolve_year_file_without_year_unchanged():
    from pathlib import Path

    assert journal.resolve_year_file(Path("accounts/main.beancount"), 2027) == Path(
        "accounts/main.beancount"
    )


def test_ensure_include_adds_line():
    root = 'option "title" "Test"\ninclude "accounts/2026.beancount"\n'
    out = journal.ensure_include(root, "accounts/2027.beancount")
    assert 'include "accounts/2027.beancount"' in out
    assert out.count('include "accounts/2026.beancount"') == 1


def test_ensure_include_noop_when_present():
    root = 'include "accounts/2027.beancount"\n'
    assert journal.ensure_include(root, "accounts/2027.beancount") == root
