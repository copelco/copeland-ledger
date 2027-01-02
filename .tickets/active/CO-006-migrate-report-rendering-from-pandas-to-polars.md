---
id: CO-006
github_issue: 6
github_url: https://github.com/copelco/copeland-ledger/issues/6
last_synced: "2027-01-02T18:12:07.489732+00:00"
synced_hash: 9c0f4870a4c2ccdbe47ec7a9f9bfa4b6da4482e4c4c9c72c92b9d4f6cf3157ce
title: Migrate report rendering from pandas to polars
assignee: "@me"
labels:
  - phase/in-progress
context:
  relates_to:
    - CO-002
---

As a copeland-ledger maintainer, I want the report and table rendering to use polars instead of pandas, so that tables render with polars' native formatting (including `pl.Config(tbl_formatting="MARKDOWN")` for the portfolio report) and copeland-ledger drops its pandas dependency.

The `beangulp-import stale` and `beangulp-import portfolio` commands and `bean-pod amortization` build pandas DataFrames for display, and `amortization.py` carries the only real pandas logic (the 180-line schedule math). A throwaway spike confirmed polars' native console formatting emits clean GitHub-compatible markdown with shape and dtype rows hidden, and that `tabulate` is not needed. The Ledger repo keeps pandas transitively via yfinance regardless, so this is scoped to copeland-ledger's own dependency set.

### To Do

- Port the amortization schedule math to polars and verify against the existing tests (the golden export test pins values and structure)
- Rework the portfolio and stale renderers onto polars DataFrames with `tbl_formatting="MARKDOWN"` (portfolio) and console formatting (stale)

## AC

- [ ] `pyproject.toml` declares polars and no longer declares pandas
- [ ] `beangulp-import portfolio` (default and `--orgs`) and `beangulp-import stale` produce the same values, ordering, and structure as today (table styling may differ)
- [ ] `bean-pod amortization` screen table and beancount export produce the same values, ordering, and structure as today (table styling may differ; confirmed by the maintainer 2027-01-02)
- [ ] Full test suite and CI pass with no behavior changes

<!-- tickets:research -->

## What pandas actually does in this package

Only 4 modules import pandas; no test file does, and there is no pandas I/O (no read*/to* file methods), no groupby, no .dt, no rolling anywhere (scout, full map in this ticket's context).

1. `amortization.py:52-124` is the only module with real pandas _logic_: `pd.date_range(freq="MS")` for month-start payment dates, a float64 frame skeleton with a 1-based period index, `cumsum` + `clip` for `principal_cum`, and a final `select_dtypes+round(2)`. The per-period amounts are closed-form from `numpy-financial` (`pmt`/`ppmt`/`ipmt`, lines 93-110), not a row-to-row recurrence — the math is fully vectorizable and the frame is mostly a vehicle for `cumsum`/rounding.
2. Everything else is display-only: `models.py:29-31` (`Statement.as_dataframe`, a `from_records` construct used only by `bean-pod preview` at `beanpod.py:33`), `beanpod.py:68-71` (`--latest-payments` mask + `pd.option_context` screen render for amortization), and `stale_accounts.py:93-109` + `beangulp_importer.py:164` (`to_dataframe` + `.to_string(index=False)` for `beangulp-import stale`).
3. The ticket's premise that "portfolio ... builds pandas DataFrames" is **not correct**: `sanitized_portfolio.py` has no pandas import at all — `render_markdown` (lines 221-284) is hand-rolled string building. Portfolio rendering would be reworked _from scratch_ onto polars, not migrated.

## What the ACs pin, and what is unguarded

- No golden/byte-level output fixtures exist for any renderer. The only byte-level check anywhere is run-vs-run determinism (`test_cli_deterministic`, portfolio and stale).
- The "byte-identical beancount export" AC is **currently untested**: no test covers `output_beancount_amortization_table` (`amortization.py:127-186`), and no CLI test covers `bean-pod amortization`. Proving byte-identity will require a new golden test first.
- Fidelity risks for a polars port of the amortization math (all float64 today): keep the same operations in the same order for bit-identical floats; keep `round(Decimal(float64), 2)` in the export (not polars decimal rounding); reproduce month-start dates; `itertuples` iteration becomes polars row iteration.
- Two existing tests are coupled to pandas layout and would break by construction: `test_stale_accounts.py:129-131` filters report rows by account name at line start (polars' default ASCII box drawing starts rows with `│`/`┌`), and `test_amortization.py:38` asserts pandas idioms (`df.shape`, `df["col"].sum()`, `df.iloc`) that rework with the frame type.
- `render_markdown` output structure is pinned by tests (exactly one `| ticker |` header, no `### ` headers, substring checks) — a polars `tbl_formatting="MARKDOWN"` render must reproduce the three-table layout or `test_render_markdown_single_positions_table` (line 199) and friends fail.

## Consumer blast radius (/Ledger)

- No Python code in the ledger repo imports `copeland_ledger` or pandas (scout). The two console scripts are the only touchpoints.
- pandas stays in the ledger environment transitively regardless: beangrow, fava-portfolio-returns, matplotlib-stubs, and yfinance all declare it (uv.lock; pandas resolves to 3.1.1). Confirms the ticket's scoping note.

## polars maintenance health (web, 2027-01)

- Release cadence: roughly monthly minors (2.1.0 and 2.2.0 shipped a month apart), semver with a published upgrade guide per breaking release. Breaking changes are announced but do appear in minor releases (2.1.0's changelog lists several), so pin discipline matters — the same lower-bound-from-lock pattern CO-002 established.
- `pl.Config.set_tbl_formatting(format="MARKDOWN")` is in the documented stable API (docs.pola.rs), so the formatting the ticket wants is not a research feature.

## Decision input for the approaches step

The research narrows the real question. pandas logic totals ~10 lines of frame operations in `amortization.py`; every other pandas use is a display path, and the one renderer the ticket most cares about (portfolio markdown) is already hand-rolled. Viable paths to weigh: (A) adopt polars as the ticket proposes (one dependency replaced by another; native table formatting is the gain); (B) drop pandas with no replacement — hand-roll the three display paths (~30-50 lines total, the portfolio precedent already exists) and compute the amortization schedule as plain rows (numpy-financial already returns the arrays; `cumsum` is one numpy call); (C) hybrid — keep a frame library only where it earns its place. Burden-first comparison deferred to the approaches step.

## Approach A fidelity experiments (run 2027-01-02, polars 2.2.0)

The maintainer picked A. Three experiments de-risk the byte-identical AC:

1. **Amortization math is bit-identical when the same numpy ops are kept.** The current code's pandas frame is a vehicle for numpy-financial closed forms (`pmt`/`ppmt`/`ipmt` with signature `(rate, period, nper, pv)`) plus `cumsum`, `clip`, and a final `.round(2)`. Recomputing with `npf` + `np.cumsum`/`np.clip`/`np.round` and building a `pl.DataFrame` from the arrays reproduces **all 7 numeric columns bit-for-bit** (sha256 of the float64 bytes equal to the pandas baseline; month-start date list equal). Consequence: the port should compute in numpy exactly as today and use polars as the storage/display frame — do **not** re-express the math in polars expressions, and keep `round(Decimal(float64), 2)` in the beancount export. One adaptation: the export reads `row.date.date()` (a pandas Timestamp); a polars row gives `dt.date` directly.
2. **The beancount export is byte-identical by construction** once the frame values are (it only reads row values + dates through Decimal rounding; the 1884-byte baseline export was captured for the future golden test — the export currently has no test at all).
3. **Polars MARKDOWN needs three hide options to be GitHub-clean.** `pl.Config(tbl_formatting="MARKDOWN")` alone emits a `shape:` line, a dtype line, and a `| --- |` alignment line. With `tbl_hide_dataframe_shape=True, tbl_hide_dtype_separator=True, tbl_hide_column_data_types=True` the output is exactly `| header |` / `|----|` / data rows — valid markdown, no post-processing. Floats render with shortest-roundtrip formatting (`31.750000000000004` → `31.75`), which is _not_ `:.1f`: the portfolio's percentage formatting must stay in Python (pre-format as strings) before building the frame.
4. **Stale CLI screen format.** Polars default box drawing breaks `test_stale_accounts.py:129-131` (rows start with `│`/`┌`, not the account name). `tbl_formatting="ASCII_NO_BORDERS"` rows start with a single space + cell text, so the existing `line.lstrip().startswith(...)` filter still passes; the AC allows the styling to differ.

Open items for the plan: a golden test for the beancount export (capture `/tmp/export_baseline.txt` as the reference, or commit a fixture); version lower bound for polars from the regenerated lock (2.2.0 at research time, monthly release cadence); whether `bean-pod preview`'s repr (pandas repr → polars repr) is acceptable as-is (no test pins it).

<!-- tickets:approaches -->

The maintainer picked approach A (2027-01-02): adopt polars per the ticket.

**A. Adopt polars (picked).** One dependency replaced by another; the package drops pandas, and every display path gets polars' native formatting. The research experiments proved the byte-identical beancount export is achievable (numpy compute + polars frame), so A's risk is bounded and the plan below sequences it.

Rejected:

- B. Drop pandas, hand-roll the three display paths, plain-rows amortization math. Cheapest diff and no new dependency, but it leaves three homegrown table formatters for a junior owner to maintain and gives up the native formatting the maintainer wants (including for `bean-pod preview`, where polars' repr is a real upgrade over the pandas one).
- C. Hybrid — keep a frame library only for amortization. Functionally A minus the display ports; it would keep pandas, the dependency this ticket exists to remove, for a 10-line computation.

<!-- tickets:plan -->

# CO-003 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace pandas with polars for all copeland-ledger report/table rendering, with the amortization beancount export staying byte-identical.

**Architecture:** Keep the amortization math in numpy/numpy-financial (bit-exact — proven in research), using polars as the storage/display frame. Portfolio markdown renders through `pl.Config(tbl_formatting="MARKDOWN", tbl_hide_dataframe_shape=True, tbl_hide_dtype_separator=True, tbl_hide_column_data_types=True)`. Stale and preview use polars console/ASCII rendering. The pandas dependency is dropped only after every port is green.

**Tech Stack:** Python 3.14, polars, numpy-financial, pydantic, click, pytest.

**Spec:** this ticket (`.tickets/draft/CO-003-migrate-report-rendering-from-pandas-to-polars.md`) — ACs plus the `research` section's experiments 1–4.

## Global Constraints

- `pyproject.toml`: polars declared, pandas NOT declared; numpy-financial unchanged.
- Beancount amortization export: byte-identical to the pandas baseline (golden test, task 1).
- Stale/portfolio: values, ordering, structure identical; table styling may differ.
- Amortization screen table and beancount export: same values, ordering, and structure; rendering is polars-style (maintainer confirmed 2027-01-02 that byte-identity is not required). The golden export test is kept as a value/structure oracle.
- Every task ends green: `uv run pytest -q` passes, `uv run pre-commit run --all-files` passes.
- Branch: `co-003-polars` off `main`; one commit per task.

## Review Focus

- Multi-year loan with `addl_principal != 0` exercises the `clip(-principal)` path — the research only proved the 1-year, no-addl case. Test added to Task 1.
- Month-start date generation across a year boundary (e.g. start 2000-07-01) — the hand-rolled date list's rollover. Test added to Task 2.
- `bean-pod preview` on a statement with zero transactions (empty frame repr) — untested path. Test added to Task 5.
- Redaction gate vs polars cell rendering (trailing spaces, empty cells) — covered by the existing `assert_sanitized` suite in Task 4 (no test changes allowed there).
- Consumers grep-ing the stale CLI's old column layout — accepted: the AC permits style changes; no action.

---

### Task 1: Golden tests for the untested amortization outputs

**Files:**

- Create: `tests/fixtures/amortization_export.txt`
- Modify: `tests/test_amortization.py`

**Interfaces:**

- Consumes: `LoanDetail`, `amortization_table(loan) -> pd.DataFrame` (pandas, as today), `output_beancount_amortization_table(df, loan)`
- Produces: the golden export file Task 2 must reproduce byte-for-byte; a CLI test pinning `bean-pod amortization` output

- [ ] **Step 1: Capture the golden export.** Run the current code (test loan from `test_amortization.py`: 5%, 1 yr, 10000, -856.07, start 2000-01-01) and write the beancount export text to `tests/fixtures/amortization_export.txt`. Also capture the same for a second loan (5%, 2 yrs, principal 200000, monthly_payment -1100, start 2000-07-01, addl_principal 100) as `tests/fixtures/amortization_export_addl.txt` — this one exercises `clip` and the mid-year date rollover.
- [ ] **Step 2: Write the failing-then-passing golden test** in `tests/test_amortization.py`:

```python
def test_beancount_export_matches_golden():
    for name in ("amortization_export.txt", "amortization_export_addl.txt"):
        # build the matching LoanDetail, run amortization_table +
        # output_beancount_amortization_table into a StringIO,
        # assert buf.getvalue() == (FIXTURES / name).read_text()
```

- [ ] **Step 3: Write the CLI pin test** `test_bean_pod_amortization_cli(tmp_path)`: write a config yaml with the second loan to `tmp_path/config.yaml`; invoke `cli` (from `copeland_ledger.scripts.beanpod`) with `["amortization", "--config-path", str(cfg), "--show-table"]`; assert exit 0 and that the output contains every row's `curr_balance` value; then invoke with `["amortization", "--config-path", str(cfg)]` (default) and assert the stdout equals the golden addl export text.
- [ ] **Step 4: Run** `uv run pytest tests/test_amortization.py -q` — Expected: PASS (baseline green on pandas; this test suite is the byte-identity oracle for Task 2).
- [ ] **Step 5: Commit** — `git add tests/fixtures/ tests/test_amortization.py && git commit -m "Add golden tests for the amortization export and CLI"`

### Task 2: Port the amortization table to a polars frame

**Files:**

- Modify: `src/copeland_ledger/amortization.py`
- Modify: `tests/test_amortization.py` (rewrite pandas-idiom assertions)

**Interfaces:**

- Consumes: numpy-financial `pmt(rate, nper, pv)`, `ppmt(rate, period, nper, pv)`, `ipmt(rate, period, nper, pv)` (arg order per research)
- Produces: `amortization_table(loan: LoanDetail) -> pl.DataFrame` with column order `date, payment, principal, interest, principal_addl, monthly_payment, curr_balance, principal_cum, currency`; `output_beancount_amortization_table(df: pl.DataFrame, loan: LoanDetail)` reading `row["date"]` as `dt.date` (no `.date()` call)

- [ ] **Step 1: Rewrite `amortization_table`** computing exactly as the research script did (numpy arrays: `npf.pmt(r/pn, n, principal)`; `npf.ppmt(r/pn, periods, n, principal)`; `npf.ipmt(...)`; `np.cumsum(principal + addl)`; `np.clip(..., -principal, None)`; `curr_balance = principal + principal_cum`; final `np.round(x, 2)` on each numeric column; month-start `dt.date` list via year rollover), then `pl.DataFrame({...})` in the pinned column order.
- [ ] **Step 2: Update `output_beancount_amortization_table`** to `df: pl.DataFrame`, iterating `df.iter_rows(named=True)`; `row["date"]` is already `dt.date`.
- [ ] **Step 3: Rewrite `test_amortization_table`** in polars idiom: `df.shape == (12, 9)`, `df["payment"].sum() == -10272.84`, `df["principal"].sum() == -10000.0`, `df["interest"].sum() == -272.89`, `df["principal_addl"].sum() == 0`, `df["monthly_payment"].sum() == -10272.84`, `df[-1]["curr_balance"] == 0`.
- [ ] **Step 4: Add** `test_amortization_table_dates_roll_over_years`: 2-year loan starting 2000-07-01 → first three dates 2000-07-01, 2000-08-01, 2000-09-01, 13th date 2001-07-01, 24 rows.
- [ ] **Step 5: Run** `uv run pytest tests/test_amortization.py -q` — Expected: PASS including both golden tests (byte-identity proof) and the new date test.
- [ ] **Step 6: Commit** — `git add src/copeland_ledger/amortization.py tests/test_amortization.py && git commit -m "Port the amortization table to a polars frame"`

### Task 3: Rework the stale renderer onto polars

**Files:**

- Modify: `src/copeland_ledger/reports/stale_accounts.py`
- Modify: `src/copeland_ledger/scripts/beangulp_importer.py` (the stale command's print)
- Modify: `tests/test_stale_accounts.py`

**Interfaces:**

- Produces: `to_frame(report: list[StaleReport]) -> pl.DataFrame` (replaces `to_dataframe`); the stale command prints via `str(df)` under `pl.Config(tbl_formatting="ASCII_NO_BORDERS")` (rows start with a space, so the existing `line.lstrip().startswith(...)` filter keeps passing)

- [ ] **Step 1: Rename/retype `to_dataframe` → `to_frame`** returning `pl.DataFrame([{...} for r in report], schema=...)` keeping the `"-"` string placeholders; update the import at `beangulp_importer.py`.
- [ ] **Step 2: Change the stale command's render** to `click.echo(str(frame))` inside `pl.Config(tbl_formatting="ASCII_NO_BORDERS")`.
- [ ] **Step 3: Update the two `to_dataframe` tests** to `to_frame` with polars access (`df.filter(pl.col("account") == ...)` / `df[0]`); the CLI tests must pass unchanged.
- [ ] **Step 4: Run** `uv run pytest tests/test_stale_accounts.py -q` — Expected: PASS.
- [ ] **Step 5: Commit** — `git add src/copeland_ledger/reports/stale_accounts.py src/copeland_ledger/scripts/beangulp_importer.py tests/test_stale_accounts.py && git commit -m "Rework the stale report onto a polars frame"`

### Task 4: Portfolio markdown via polars tbl_formatting

**Files:**

- Modify: `src/copeland_ledger/reports/sanitized_portfolio.py` (`render_markdown` only)

**Interfaces:**

- Consumes: `PortfolioReport` dataclasses (task-agnostic), the MARKDOWN render recipe from research experiment 3
- Produces: identical markdown text to today (section headers, exact table structure) — the existing tests are the gate and must pass unchanged

- [ ] **Step 1: Rebuild `render_markdown`** to construct one `pl.DataFrame` per table (account allocation, asset classes, positions) with pre-formatted cell strings (weights as `"55.0%"` — polars float rendering is not `:.1f`, so formatting stays in Python), then render each with the four-option `pl.Config` and assemble the final text exactly as today (title line, section headers, table blocks, trailing newline).
- [ ] **Step 2: Run** `uv run pytest tests/test_sanitized_portfolio.py -q` — Expected: PASS with NO test changes (the structure pins: one `| ticker |`, no `### `, substring values, redaction suite). If a test fails, the renderer output drifted — fix the renderer, never the test.
- [ ] **Step 3: Commit** — `git add src/copeland_ledger/reports/sanitized_portfolio.py && git commit -m "Render portfolio markdown via polars tbl_formatting"`

### Task 5: `Statement.as_frame` and the preview command

**Files:**

- Modify: `src/copeland_ledger/models.py`
- Modify: `src/copeland_ledger/scripts/beanpod.py` (preview)

**Interfaces:**

- Produces: `Statement.as_frame() -> pl.DataFrame` (replaces `as_dataframe`; `InvestStatement` inherits it); preview prints `str(frame)`

- [ ] **Step 1: Rename `as_dataframe` → `as_frame`** building `pl.DataFrame([t.model_dump() for t in self.transactions])`; update the `bean-pod preview` print.
- [ ] **Step 2: Add** `test_bean_pod_preview_empty_statement(tmp_path)`: a bank QFX with an empty `BANKTRANLIST` (the existing fixture minus its `STMTTRN` lines) → `preview` exits 0 (empty frame repr, no crash).
- [ ] **Step 3: Run** `uv run pytest -q` — Expected: PASS (the existing preview substring test passes unchanged).
- [ ] **Step 4: Commit** — `git add src/copeland_ledger/models.py src/copeland_ledger/scripts/beanpod.py tests/qfx/test_load.py && git commit -m "Replace Statement.as_dataframe with a polars frame"`

### Task 6: Drop pandas, declare polars, final lock

**Files:**

- Modify: `pyproject.toml`, `uv.lock`

- [ ] **Step 1: Edit `pyproject.toml`**: remove `pandas>=3.0.6`; add `polars` with its lower bound taken from the regenerated `uv.lock` (the established CO-002 pattern: bound == locked version).
- [ ] **Step 2: `uv lock`, then `uv lock --locked`** (second run must be a no-op).
- [ ] **Step 3: Run** `uv run pytest -q` (expect 90+ passed), `uv run pre-commit run --all-files` (all Passed — grep each line, do not rely on a count), `uv build --wheel`.
- [ ] **Step 4: Commit** — `git add pyproject.toml uv.lock && git commit -m "Swap pandas for polars in the package dependencies"`

## Closing (after the branch is merged)

- Ledger repo re-lock: `uv lock` in `/Ledger` picks up the new copeland-ledger commit and drops nothing the ledger needs directly (pandas stays transitively via beangrow/yfinance/fava-portfolio-returns). No pyproject change expected; confirm with the lock diff.
