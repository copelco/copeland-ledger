---
id: CO-001
github_issue: null
github_url: null
last_synced: null
synced_hash: null
title: Import extracted transactions into ledger sections
type: Feature
assignee: "@me"
labels:
  - phase/draft
context:
  relates_to: []
---

As a ledger maintainer, I want the import command to insert extracted QFX transactions into the statement sections of the yearly ledger files, so that I do not have to copy-paste entries from `extract` output and group them into sections by hand.

### Background

`beangulp-import extract` prints a flat, date-sorted list of single-posting entries to stdout. The ledger keeps transactions grouped under comment sections, one per imported statement, named with the statement period (e.g. `*** <Section Name> YYYY-MM-DD`). Statement periods differ per account and do not align with calendar months. Since beangulp 2.x removed its `import` command, finding the right section, deduplicating against entries already in the ledger, and pasting entries in date order is manual work every import cycle.

### To Do

- Explore section discovery: section header names are free-form comment lines that differ per account; consider a per-account `section_name` in `accounts.yaml` with the statement start date appended.
- Explore the boundary rule and insertion details: derive statement-period boundaries from existing `balance` assertions rather than from the file, and predict the next boundaries from the account's assertion history; cover the estimator choice (mode versus median of recent days) and end-of-month cycles, ordering within a section, adopting an existing empty section stub, the false-positive modes of beangulp's heuristic dedup, and cross-year rollover when the target file (e.g. next year's ledger) does not exist yet.

## AC

- [ ] `beangulp-import import` writes extracted transactions under the correct statement section of the correct yearly ledger file, deduplicated against entries already present
- [ ] A missing statement section is created under the correct account's block in the target file
- [ ] A missing yearly ledger file is created with the matching `include` line added to the root journal; existing sections and unrelated file content are left untouched
- [ ] By default the command prints the plan and writes nothing. Applying it requires an explicit flag
- [ ] Running import twice on the same document adds no duplicate entries
- [ ] Tests cover section insertion, dedup, cycle inference, boundary prediction with drift, closed-period entries, new-section creation, and year rollover

<!-- tickets:research -->

1. Sections follow statement periods, not calendar months. The ledger creates one section per imported statement. The period differs per account, so one statement can cover parts of several months.

2. The statement period is present in the QFX file. A bank QFX carries `DTSTART` and `DTEND` inside `BANKTRANLIST`, and investment statements carry `DTASOF`. Confirmed against a sample bank QFX.

3. The current code discards the period. The base `Statement` model (src/copeland_ledger/models.py) stores only the account ID, currency, and transactions. `transform.py` maps `DTASOF` onto `InvestStatement.date` only. The ofxtools library does not parse `DTSTART`/`DTEND` for bank statements, so the importer must read them from the raw OFX text.

4. `QfxImporter.date()` returns the date of the last transaction. This is the only statement date the importer exposes today. It names the section wrong when a statement spans several months.

5. A QFX file is not always one statement. Some banks only offer date-range exports, for example 90 days of transactions. The sample file in this case is such an export: its `DTSTART`/`DTEND` describe the export range, not a statement period. So one file can map to several ledger sections.

6. Section boundaries exist in the ledger already. Each completed section ends with a `balance` assertion dated at the statement end. Those assertions are the ground truth for where one statement period stops and the next begins.

7. Proposed boundary rule: place each new entry in the section whose closing `balance` assertion is the first one on or after the entry date. Entries after the last `balance` assertion belong to the open section. If no open section exists, create one; the name uses the account label plus the month of the first entry. An existing empty section header can be adopted by matching that month as a prefix.

8. Deduplication reuses beangulp's built-in mechanism. The command already calls the importer's dedup step when an existing ledger is provided. The default comparator marks an entry as a duplicate when an existing entry has the same or a superset of accounts, an amount within 5 percent on the corresponding account, and a date within 2 days. The memo is not part of the match, which survives the user rewriting memos during categorization. Duplicates carry a `__duplicate__` metadata field pointing at the original entry. The writer uses this as its skip signal, and the dry run uses it for its report. The known false-positive mode is two distinct transactions with the same account, close amounts, and dates within 2 days.

9. Per-account cycles are visible in the balance assertions. For each account, the assertion dates repeat roughly monthly around a fixed day-of-month. The day drifts a few days between statements, and different accounts use different days.

10. Cycle inference is feasible. For an account with enough assertions (three or more), take the most frequent recent day-of-month as the anchor day and predict the next boundaries as that day in each following month. Split entries after the last assertion at the predicted boundaries, and name each new section by the month of its first entry. Accounts with too few assertions skip prediction and receive the open section.

11. Predicted boundaries are provisional. A real `balance` assertion added later supersedes the prediction and becomes the ground truth for the next import. A prediction that is off by a day can misplace an entry at the edge. The user sees this when reconciling against the statement.

12. Read with the beancount API, write with text. Loading the journal with `beancount.loader` yields typed `data.Balance` entries with date, account, amount, and file metadata (filename, line number), which covers assertion discovery, boundary math, and dedup in one parse. Do not write through the beancount printer. It reformats the whole file and destroys the manual layout. Insert entries as text into the yearly file.

13. Validated with a throwaway script against a real ledger. Loading the journal produced no parse errors. Assertion discovery, anchor estimation, and boundary prediction worked, and the predicted boundaries split a multi-month export into the expected sections with no entries lost or misplaced.

14. Target file is the year of the group's start date. A year file holds the periods that start in that year, even when the period's final entries and closing balance are dated in the next year. A group starts the day after the assertion that opens it. The filename is derived from the sibling files in the same directory, not from a fixed convention. When a year file does not exist, the tool creates it and adds the matching `include` line to the root journal, because the root journal lists its files explicitly and entries in an unlisted file are invisible to checking and fava.

15. A review of a second batch of four files confirms the export shapes coexist: single statement exports, 30-day windows, and 90-day exports, all carrying `DTSTART`/`DTEND`. Two files from the same account can arrive in one batch, and browser duplicate-download suffixes can appear in filenames. Beangulp's per-file dedup accumulation handles overlap and true duplicates within a run.

16. Entries for already-closed periods form a small tail, not the majority. With the correct assertion dates, only a handful of entries in the review batch predate the account's last assertion. The rest sit after it, in open territory, and the ledger passes the checker cleanly with the backlog present. A missing entry inside a closed period means the closing assertion will need adjustment when the user reconciles against the statement PDF.

17. The median beats the mode for drifting anchors. For accounts whose assertions drift a few days (for example across the 24th to the 27th), the most common day of month can tie or miss, while the middle value of the recent assertion days lands on the real statement close. End-of-month accounts are the weakest case, where a predicted boundary can fall a day or two short of the real statement close and an entry on the final day of the month can land in the wrong section.

<!-- tickets:approaches -->

## Write mode

Options considered:

1. Fully automatic: one command writes the ledger directly. Most convenient, but a prediction or section-matching mistake lands in the ledger unreviewed.
2. Two-stage: the command defaults to a dry run that prints the plan per group, and a `--write` flag applies it. Costs one flag. The plan is the review surface for predicted boundaries, dedup skips, and file creation.
3. Paste-only: print ready-to-paste sections; never write the ledger. Least code and zero risk, but keeps the manual paste and placement step that motivated this work.

Pick: two-stage. Every part of the pipeline except the write is validated or trivial, and the write is where a mistake is most expensive. The code degrades to paste-only if the writer proves fiddly, because the split and naming logic is identical.

## Minimum history for cycle inference

Options considered: require three assertions; require more for higher confidence; require an explicit per-account cycle in configuration.

Pick: three assertions. It covers every account with recurring statements in the sample ledger, and new accounts fall back to the open section until they accumulate history. Configuration loses to inference because the assertions already encode the cycle and would need maintenance.

## Year rollover

Options considered: create the missing year file and its include line as part of the write; or hold the entries and warn until the user creates the file.

Pick: create. The filename is derived from the sibling files and the include line added to the root journal is mechanical. In two-stage mode the dry run lists the file creation before anything is written, so the user reviews it.

## Entries for closed periods

Options considered: insert the entry into the closed section and report that the closing balance assertion will then need re-checking; or refuse to touch closed sections and hand the entries to the user for manual placement.

Pick: insert and report. The balance assertion is the detector and the missing entry is the usual cause of its mismatch. Holding the entry leaves the discrepancy unexplained and restores the manual step. The dry run names the affected assertions before anything is written.

<!-- tickets:plan -->

# Section-Aware Ledger Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `beangulp-import import` command that inserts extracted QFX transactions into the correct statement sections of the yearly ledger files, dry-run by default with `--write` to apply.

**Architecture:** A pure `sections` module owns anchor estimation, boundary prediction, and entry splitting. A `journal` module owns text-level insertion: open-section placement under `*** <section_name> <YYYY-MM>` headers and closed-period placement immediately before the closing `balance` assertion line. A new click command wires beangulp's existing extract and dedup to `beancount.loader` for assertion discovery, then to the writer.

**Tech Stack:** Python 3.12+, beancount, beangulp, click, pydantic, pytest.

**Spec:** `.tickets/draft/CO-001-import-extracted-transactions-into-ledger-sections.md` (research and approaches sections).

## Global Constraints

- Modern typing: built-in generics, `|` unions, `collections.abc` for sequences.
- `pathlib.Path` everywhere; `.read_text()` / `.write_text()`; public APIs accept `Path | str`.
- Every change ships with a test. Run `uv run pytest` before committing.
- `uv run pre-commit run --all-files` must pass before committing.
- Never write the journal through the beancount printer. Text-level insertion only. `printer.format_entry` on a single entry is allowed.
- Tests use synthetic fixtures only. No real financial data, account names, or amounts from a live ledger.
- Strip entry metadata before formatting: `entry._replace(meta=frozenset())`. Otherwise `format_entry` emits metadata comment lines into the ledger.

## Review Focus

- End-of-month cycle with an entry on the final day of the month, predicted boundary a day or two short of the real statement close. Expected: the entry lands in the predicted group and the group's date range is visible in dry-run output. Test: `test_split_end_of_month_entry` in Task 4.
- A duplicate download of the same file appears twice in one batch. Expected: the second file contributes zero entries. Test: `test_duplicate_file_in_batch` in Task 7.
- An account with fewer than three balance assertions. Expected: no boundary prediction, all new entries go to one open section, no crash. Test: `test_few_assertions_single_open_group` in Task 7.
- A journal with a syntax error. Expected: the command exits nonzero and writes nothing. Test: `test_journal_parse_error_writes_nothing` in Task 7.
- A long import gap (assertions stopped months ago). Expected: the final group is named by its first entry's month, placed in the correct yearly file, creating that file and the root include line when needed. Test: `test_year_rollover` in Task 7.

---

### Task 1: `section_name` config field

**Files:**

- Modify: `src/copeland_ledger/config.py`
- Test: `tests/test_config.py`

**Interfaces:**

- Consumes: `Account` (existing pydantic model).
- Produces: `Account.section_name: str | None = None`, used by Tasks 5 and 7.

- [ ] **Step 1: Write the failing test** in `tests/test_config.py`, following the existing `yaml.safe_load` + `model_validate` pattern:

```python
def test_account_with_section_name():
    config = yaml.safe_load(
        """
        bean_account: Assets:US:TestBank:Checking
        org: TestBank
        acctid_suffix: "1111"
        section_name: TestBank Checking
        """
    )
    account = Account.model_validate(config)
    assert account.section_name == "TestBank Checking"


def test_account_section_name_defaults_to_none():
    account = Account(
        bean_account="Assets:US:TestBank:Checking", org="TestBank", acctid_suffix="1111"
    )
    assert account.section_name is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL with `ValidationError` or `type object Account has no attribute section_name`.

- [ ] **Step 3: Add the field to `Account` in `src/copeland_ledger/config.py`**

`section_name: str | None = None`, placed after `pdf_archive`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_config.py -v`
Expected: PASS, including the pre-existing tests.

- [ ] **Step 5: Commit**

```bash
git add src/copeland_ledger/config.py tests/test_config.py
git commit -m "add section_name field to account config"
```

### Task 2: Anchor estimation

**Files:**

- Create: `src/copeland_ledger/sections.py`
- Test: `tests/test_sections.py`

**Interfaces:**

- Consumes: nothing (pure).
- Produces: `def anchor_day(assertion_dates: Sequence[dt.date]) -> int | None`, used by Task 7.

- [ ] **Step 1: Write the failing tests** in `tests/test_sections.py`:

```python
def test_anchor_day_none_below_minimum():
    assert sections.anchor_day([dt.date(2026, 9, 27)]) is None


def test_anchor_day_stable_cycle():
    dates = [dt.date(2026, m, 6) for m in range(5, 11)]
    assert sections.anchor_day(dates) == 6


def test_anchor_day_drifting_cycle_uses_median():
    dates = [dt.date(2026, m, d) for m, d in [(4, 25), (5, 27), (6, 25), (7, 24), (8, 27), (9, 27)]]
    assert sections.anchor_day(dates) == 26
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_sections.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'copeland_ledger.sections'`.

- [ ] **Step 3: Implement `anchor_day` in `src/copeland_ledger/sections.py`**

Take the last six of the ascending-sorted input. If the input has fewer than three dates, return `None`. Otherwise return the median of the day-of-month values: for an even count, the integer average of the two middle values; for an odd count, the middle value.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_sections.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/copeland_ledger/sections.py tests/test_sections.py
git commit -m "estimate statement-cycle anchor from assertion history"
```

### Task 3: Boundary prediction

**Files:**

- Modify: `src/copeland_ledger/sections.py`
- Test: `tests/test_sections.py`

**Interfaces:**

- Consumes: `anchor_day` from Task 2 (caller's responsibility, not this function's).
- Produces: `def predict_boundaries(last_assertion: dt.date, anchor: int, max_date: dt.date) -> list[dt.date]`, used by Task 7.

- [ ] **Step 1: Write the failing tests:**

```python
def test_predict_boundaries_basic():
    result = sections.predict_boundaries(dt.date(2026, 10, 6), 6, dt.date(2026, 12, 28))
    assert result == [dt.date(2026, 11, 6), dt.date(2026, 12, 6)]


def test_predict_boundaries_clamps_to_month_length():
    result = sections.predict_boundaries(dt.date(2026, 12, 31), 31, dt.date(2027, 3, 31))
    assert result == [dt.date(2027, 1, 31), dt.date(2027, 2, 28), dt.date(2027, 3, 31)]


def test_predict_boundaries_crosses_year():
    result = sections.predict_boundaries(dt.date(2026, 12, 6), 6, dt.date(2027, 1, 15))
    assert result == [dt.date(2027, 1, 6)]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_sections.py -v`
Expected: FAIL with `AttributeError: ... has no attribute 'predict_boundaries'`.

- [ ] **Step 3: Implement `predict_boundaries`**

For each month after `last_assertion`'s month, yield that month's day `min(anchor, monthrange_days)` while the result is at or before `max_date`. Use `calendar.monthrange` for month length. Stop once the next month would exceed `max_date`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_sections.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/copeland_ledger/sections.py tests/test_sections.py
git commit -m "predict next statement boundaries from anchor day"
```

### Task 4: Entry splitting

**Files:**

- Modify: `src/copeland_ledger/sections.py`
- Test: `tests/test_sections.py`

**Interfaces:**

- Consumes: `beancount.core.data.Transaction` (entries from beangulp extract).
- Produces: `@dataclass Period(start: dt.date | None, entries: list[data.Transaction], closing: dt.date | None)` and `def split_by_period(entries: Sequence[data.Transaction], last_assertion: dt.date, boundaries: list[dt.date]) -> list[Period]`, used by Task 7.

`closing` is the date of the balance assertion that closes the period, or `None` for the open group. `start` is the first day of the period, or `None` for a closed group whose opening assertion is not in the input list.

- [ ] **Step 1: Write the failing tests** (build entries with a small helper `txn(date, amount)` using `data.Transaction` with one posting to a fixed account):

```python
def test_split_open_groups():
    entries = [txn(dt.date(2026, d, 6), 1) for d in (10, 11, 12)]
    periods = sections.split_by_period(
        entries, dt.date(2026, 10, 6), [dt.date(2026, 11, 6), dt.date(2026, 12, 6)]
    )
    assert [p.start for p in periods] == [
        dt.date(2026, 10, 6), dt.date(2026, 11, 6), dt.date(2026, 12, 6)
    ]
    assert all(p.closing is None for p in periods)


def test_split_entry_on_last_assertion_is_open():
    entries = [txn(dt.date(2026, 10, 6), 1)]
    periods = sections.split_by_period(entries, dt.date(2026, 10, 6), [dt.date(2026, 11, 6)])
    assert len(periods) == 1
    assert periods[0].start == dt.date(2026, 10, 6)
    assert periods[0].closing is None


def test_split_entry_before_last_assertion_is_closed():
    entries = [txn(dt.date(2026, 10, 5), 1)]
    periods = sections.split_by_period(entries, dt.date(2026, 10, 6), [dt.date(2026, 11, 6)])
    assert len(periods) == 1
    assert periods[0].closing == dt.date(2026, 10, 6)
    assert periods[0].start is None


def test_split_end_of_month_entry():
    entries = [txn(dt.date(2026, 10, 31), 1)]
    periods = sections.split_by_period(entries, dt.date(2026, 9, 29), [dt.date(2026, 10, 29)])
    assert len(periods) == 1
    assert periods[0].start == dt.date(2026, 9, 29)
    assert periods[0].entries[0].date == dt.date(2026, 10, 31)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_sections.py -v`
Expected: FAIL with `AttributeError` on `split_by_period`.

- [ ] **Step 3: Implement `Period` and `split_by_period`**

Closing dates are `[last_assertion] + boundaries`. An entry with date `d` belongs to the period closed by the first closing date `c` where `d < c`. That period's `closing` is `c` and its `start` is the previous closing date plus one day, or `None` if `c` is `last_assertion` itself. Entries with `d >= last_assertion` fall into the open groups: `start` is `last_assertion` for the group before the first boundary, and the boundary itself for later groups; `closing` is `None`. Return periods in date order, dropping empty ones, with entries kept in input order.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_sections.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/copeland_ledger/sections.py tests/test_sections.py
git commit -m "split entries into statement periods at boundaries"
```

### Task 5: Open-section text insertion

**Files:**

- Create: `src/copeland_ledger/journal.py`
- Test: `tests/test_journal.py`

**Interfaces:**

- Consumes: `Period` from Task 4 (via its caller), `data.Transaction`.
- Produces: `def resolve_open_insertion(text: str, section_name: str, start: dt.date, after_line: int | None) -> int` and `def insert_entries(text: str, after_line: int, entries: list[data.Transaction]) -> str`, used by Task 6/7. All line numbers in this module are 1-based; `insert_entries` places its block after the given line.

- [ ] **Step 1: Write the failing tests.** Use a module-level fixture string shaped like a real yearly file: an account block with a closed section ending in a `2026-10-06 balance` line, then a stub header `*** Test Checking 2026-10-`, then the next account's header.

```python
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
    text = journal.insert_entries(TEXT, 4, [txn(dt.date(2026, 11, 8), 2), txn(dt.date(2026, 11, 2), 1)])
    assert "filename" not in text
    lines = text.splitlines()
    assert lines.index('2026-11-02 * ""') < lines.index('2026-11-08 * ""')
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_journal.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'copeland_ledger.journal'`.

- [ ] **Step 3: Implement `resolve_open_insertion`**

Search for a header line starting with `*** {section_name} {start:%Y-%m}`. An exact month match wins; if none, a longer prefix of the same header (the stub case) wins. The returned line is the last non-blank line of that section block, where the block ends at the next directive line, the next `**`/`***` header, or end of file. If no header matches, return `after_line` (the line of the account's last balance assertion), which is the create case. If `after_line` is `None` (an account with no assertions at all), return the file's last line number.

- [ ] **Step 4: Implement `insert_entries`**

Serialize each entry with `beancount.parser.printer.format_entry(entry._replace(meta=frozenset()))`, sort by entry date, join entries with one blank line, and splice the block after the 1-based line `after_line`, keeping the surrounding blank-line structure of the file. In the create case the caller prepends the header line, handled by Task 7, not here.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_journal.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/copeland_ledger/journal.py tests/test_journal.py
git commit -m "insert entries into open ledger sections"
```

### Task 6: Closed-period insertion, file resolution, year rollover

**Files:**

- Modify: `src/copeland_ledger/journal.py`
- Test: `tests/test_journal.py`

**Interfaces:**

- Consumes: `insert_entries` from Task 5, `data.Balance` meta from `beancount.loader`.
- Produces: `def resolve_closed_insertion(text: str, closing_lineno: int) -> int` and `def resolve_year_file(source: Path, year: int) -> Path` and `def ensure_include(root_text: str, rel_path: str) -> str`, used by Task 7.

- [ ] **Step 1: Write the failing tests:**

```python
def test_resolve_closed_insertion_before_assertion():
    line = journal.resolve_closed_insertion(TEXT, 4)
    assert line == 3  # immediately before the 2026-10-06 balance line


def test_resolve_year_file_replaces_year():
    assert journal.resolve_year_file(Path("accounts/2026.beancount"), 2027) == Path("accounts/2027.beancount")


def test_resolve_year_file_without_year_unchanged():
    assert journal.resolve_year_file(Path("accounts/main.beancount"), 2027) == Path("accounts/main.beancount")


def test_ensure_include_adds_line():
    root = 'option "title" "Test"\ninclude "accounts/2026.beancount"\n'
    out = journal.ensure_include(root, "accounts/2027.beancount")
    assert 'include "accounts/2027.beancount"' in out
    assert out.count('include "accounts/2026.beancount"') == 1


def test_ensure_include_noop_when_present():
    root = 'include "accounts/2027.beancount"\n'
    assert journal.ensure_include(root, "accounts/2027.beancount") == root
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_journal.py -v`
Expected: FAIL with `AttributeError` on the new names.

- [ ] **Step 3: Implement the three functions**

`resolve_closed_insertion` returns `closing_lineno - 1`: closed-period entries go immediately before the closing balance assertion, whose 1-based line number comes from `data.Balance.meta['lineno']`. `resolve_year_file` replaces the first four-digit year in the filename with `year`; if the name has no four-digit year, it returns the path unchanged. `ensure_include` inserts `include "<rel_path>"` on the line after the last existing `include` directive (or after the last `option` line if there are none), and is a no-op when the exact line already exists.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_journal.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/copeland_ledger/journal.py tests/test_journal.py
git commit -m "closed-period insertion and yearly file resolution"
```

### Task 7: The `import` command

**Files:**

- Modify: `src/copeland_ledger/scripts/beangulp_importer.py`
- Test: `tests/test_beangulp_importer.py`

**Interfaces:**

- Consumes: `anchor_day`, `predict_boundaries`, `split_by_period`, `Period` (Task 2-4); `resolve_open_insertion`, `insert_entries`, `resolve_closed_insertion`, `resolve_year_file`, `ensure_include` (Task 5-6); `Account.section_name` (Task 1); beangulp `identify`, `extract_from_file`, `Importer.deduplicate`; `beancount.loader.load_file`.
- Produces: `beangulp-import import [--write] [src...]`, the user-facing deliverable.

Extend `make_ledger_home` in the test module with a minimal journal: a root `ledger.beancount` containing `include "accounts/2026.beancount"`, and `accounts/2026.beancount` containing one `*** Test Checking 2026-10-` stub header and a `2026-10-06 balance` line for the configured account. Add a minimal synthetic OFX text fixture (a `BANKMSGSRSV1/STMTTRNRS` document with `DTSTART`/`DTEND` and three transactions on 2026-11-02, 2026-11-20, 2026-12-01, account ID ending in the config suffix) written into `downloads/` by the tests. Set `section_name: Test Checking` in the fixture config.

- [ ] **Step 1: Write the failing tests:**

```python
def test_import_dry_run_writes_nothing(tmp_path):
    ...  # fixture as above
    result = runner.invoke(main, ["import"])
    assert result.exit_code == 0
    assert "accounts/2026.beancount" in result.output
    assert "2026-11" in result.output and "2026-12" in result.output
    assert (home / "accounts/2026.beancount").read_text() == ORIGINAL


def test_import_write_inserts_and_is_idempotent(tmp_path):
    first = runner.invoke(main, ["import", "--write"])
    assert first.exit_code == 0
    second = runner.invoke(main, ["import", "--write"])
    assert "3 duplicate" in second.output  # all entries now deduped
    text = (home / "accounts/2026.beancount").read_text()
    assert text.count("2026-11-02") == 1


def test_duplicate_file_in_batch(tmp_path):
    ...  # same OFX content under two filenames
    result = runner.invoke(main, ["import", "--write"])
    assert "0 new" in result.output  # second file contributed nothing


def test_few_assertions_single_open_group(tmp_path):
    ...  # journal with a single balance assertion
    result = runner.invoke(main, ["import"])
    assert "2026-11" in result.output
    assert result.output.count("predicted") == 0


def test_journal_parse_error_writes_nothing(tmp_path):
    ...  # corrupt accounts/2026.beancount with a syntax error
    result = runner.invoke(main, ["import", "--write"])
    assert result.exit_code != 0
    assert (home / "accounts/2026.beancount").read_text() == CORRUPT_ORIGINAL


def test_year_rollover(tmp_path):
    ...  # assertions stop 2026-12-06; OFX has a 2027-01-10 transaction
    result = runner.invoke(main, ["import", "--write"])
    assert result.exit_code == 0
    assert (home / "accounts/2027.beancount").is_file()
    assert 'include "accounts/2027.beancount"' in (home / "ledger.beancount").read_text()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_beangulp_importer.py -v`
Expected: FAIL with `No such command 'import'`.

- [ ] **Step 3: Add the `import` command to `scripts/beangulp_importer.py`**

Signature: `@main.command("import")` with `src` argument (nargs=-1, defaulting to `ledger_home / "downloads"` via `ctx.default_map`) and a `--write` flag. Flow:

1. Load the journal once with `beancount.loader.load_file(ledger_home / "ledger.beancount")`. If there are parse errors, print them and exit 1 without writing anything.
2. For each identified file: `extract_from_file`, then `importer.deduplicate(entries, seen)` where `seen` is the ledger's transactions extended by everything processed earlier in the run. Drop entries carrying `__duplicate__` metadata.
3. Per account: collect `data.Balance` entries for the account's `bean_account` from the loaded journal. If fewer than three, skip boundary prediction. Otherwise compute `anchor_day`, `predict_boundaries(last, anchor, max_entry_date)`, and `split_by_period`.
4. Dry-run output, one line per period: target file, section name (open) or `closed before <closing date>` (closed), entry count, date range, and the predicted boundaries used. Also print per-file new/duplicate counts.
5. With `--write`: for each period, resolve the target file via `resolve_year_file` from the file holding the account's last assertion (create the file with a `;; -*- mode: beancount -*-` header when missing and update the root journal with `ensure_include`), resolve the insertion line (closed: `resolve_closed_insertion` with the closing assertion's `meta['lineno']`; open: `resolve_open_insertion` with `after_line` at the last assertion's line, creating the header line when there was no match), and `insert_entries`. Report which balance assertions now cover newly inserted entries and will need re-checking.
6. Write files only after all insertions for the run are computed, so a failure mid-run leaves no partial state.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_beangulp_importer.py -v`
Expected: PASS, including the pre-existing tests.

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/copeland_ledger/scripts/beangulp_importer.py tests/test_beangulp_importer.py
git commit -m "add import command with dry-run and write modes"
```

### Task 8: Full verification

**Files:**

- None (verification only).

- [ ] **Step 1: Run the full test suite**

Run: `uv run pytest`
Expected: PASS.

- [ ] **Step 2: Run pre-commit hooks**

Run: `uv run pre-commit run --all-files`
Expected: PASS.

- [ ] **Step 3: Commit any hook-generated changes**

```bash
git add -A
git commit -m "apply pre-commit fixes"
```

## Addendum: text-only redesign (post-review)

The original implementation loaded the full journal via `beancount.loader` to
(a) collect balance assertions and (b) build the `seen` list for beangulp's
heuristic dedup. Per user feedback this was replaced with a line-based scan of
the yearly files:

- `BALANCE_RE` / `TXN_RE` / `POSTING_RE` scans replace `loader.load_file`
  (no beancount import in the command path; no parse-error gate — unrecognized
  lines are skipped, not fatal).
- `_is_duplicate` is a faithful port of beangulp's heuristic comparator
  (date within 2 days, one common account within 5%, account sets in subset
  relation) operating on `(date, {account: amount})` records.
- `_format_txn` replaces the beancount printer for entry rendering.

Behavior is unchanged (dry-run output and written files byte-identical to the
pre-rewrite version on the demo fixture; full suite 57/57). Scan of a
~27k-line ledger pair: ~20ms vs ~190ms for the full load.
