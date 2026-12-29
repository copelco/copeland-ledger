import datetime as dt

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


def test_resolve_exact_header():
    line = journal.resolve_open_insertion(TEXT, "Test Checking", dt.date(2026, 11, 6), after_line=4)
    assert TEXT.splitlines()[line - 1].startswith("*** Test Checking 2026-11")


def test_resolve_adopts_stub():
    line = journal.resolve_open_insertion(TEXT, "Test Checking", dt.date(2026, 10, 6), after_line=4)
    assert TEXT.splitlines()[line - 1].startswith("*** Test Checking 2026-10-")


def test_resolve_creates_after_last_assertion():
    line = journal.resolve_open_insertion(TEXT, "Test Checking", dt.date(2026, 12, 6), after_line=4)
    assert line == 5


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
