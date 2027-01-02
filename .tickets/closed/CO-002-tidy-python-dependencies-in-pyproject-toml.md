---
id: CO-002
github_issue: null
github_url: null
last_synced: "2027-01-02T17:41:39.350265+00:00"
synced_hash: null
title: Match dependencies and README to the package role
type: Task
assignee: "@me"
labels:
  - phase/done
context:
  relates_to: []
---

As a copeland-ledger maintainer, I want the package to declare only the dependencies its own code and console scripts need, so that the ledger repository that installs it owns its user tools (fava, bean-price) and the package stays complete for any consumer.

### Background

Copeland-ledger is an installable package that a ledger repository installs as a git dependency. The package `pyproject.toml` still declares user-facing tools (`fava`, `fava-investor`, `beanprice`, `beanquery`, `keyring`, `rich`) that belong to the consumer environment, while the package's own imports of `beangulp` and `yaml` go undeclared. Two dependencies float on git `@master` pins, and the README still teaches readers to run `fava`, `bean-check`, and `bean-price` from the package environment.

### To Do

- Confirm the dependency set the package must keep (the console-script imports) and verify the imported `ofxtools` symbols exist in the PyPI release before switching that source. Add an end-to-end investment QFX fixture to the suite, which today covers only the bank-statement path.
- Rewrite the README setup for a consumer ledger project, and remove the `fava`, `bean-check`, and `bean-price` run instructions that assume the package is the primary environment.

## AC

- [x] `dependencies` contains exactly the packages the code imports: beancount, beangulp, click, numpy-financial, ofxtools, pandas, pydantic, pypdf, structlog, pyyaml
- [x] fava, fava-investor, beanprice, beanquery, keyring, and rich are removed from the package dependencies
- [x] `ofxtools` resolves from a PyPI release instead of git `@master` (1.6.0, the release current at lock time), `pytest` passes against it, and `bean-pod preview` parses one bank and one investment QFX fixture end-to-end
- [x] Version lower bounds match the versions in the regenerated `uv.lock` (e.g. `pandas>=3.0.6`), and `uv lock --locked` passes
- [x] The README no longer instructs running fava, bean-check, or bean-price, and its setup section describes installing the package into a ledger project
- [x] The hatch `allow-direct-references` flag is removed and `uv build` still produces an installable wheel
- ~~A clean-install CI job installs that wheel into a fresh venv without the dev group; in it, `beangulp-import --help` and `bean-pod --help` exit 0, and `beangulp-import identify` exits 0 against an empty downloads directory~~ — dropped at the maintainer's request before merge (PR #5 ships without the job)
- [x] A fresh consumer project that depends on the package passes `uv sync --locked`
- [x] `uv run pytest` passes in the package repo

Done (2027-01-02): merged as PR #5. The new-consumer check ran as the Ledger repo's re-lock (LE-003).

### Notes

Dropping these dependencies removes fava and its stack from consumer environments that get them only through copeland-ledger. The ledger repository must declare the tools it still runs in its own `pyproject.toml`; track that change as a separate ticket in the ledger repo. `beanprice` keeps reaching that environment through `beangrow`, but from PyPI 2.1.0, which lacks the 7 post-release commits on `master`. Decision: keep beanprice on git. The pin moves to the ledger repo's own `pyproject.toml` (git source fixed to commit `ab9e0cc`), tracked as a companion draft ticket in the ledger repo.

The scripts import private beangulp objects (`beangulp._archive`, `_extract`, `_identify`, `_importer`). They exist in 0.2.0, but a later beangulp can rename them freely. Bound the dependency (e.g. `beangulp>=0.2.0,<1.0`) until beangulp 1.0 freezes that API.

<!-- tickets:research -->

## What the code imports

1. The code in `src/` and `tests/` imports ten third-party packages: `beancount`, `beangulp`, `click`, `numpy-financial`, `pandas`, `pypdf`, `pydantic`, `structlog`, `ofxtools`, and `yaml`.
2. `pyproject.toml` omits two of them: `beangulp` and `yaml`.
3. `beangulp` is a separate PyPI package (0.2.0). It does not ship inside `beancount` 3.2.3. The beancount package file list holds zero `beangulp/` files. The import works today only because `fava` depends on `beangulp`.
4. `yaml` reaches the environment only through dev-group packages. An install without the dev group fails at `import yaml`. The ledger repo `/Ledger` declares `pyyaml>=6.0.5` as its own dependency. That declaration works around the missing one here.

## What the user runs from this environment

The README documents these commands:

- `uv run beangulp-import ...` and `uv run bean-pod ...` (the package's own console scripts)
- `uv run fava $LEDGER_HOME/ledger.beancount`
- `uv run bean-check $LEDGER_HOME/ledger.beancount` (a beancount tool)
- `uv run bean-price --update ...` (stock price fetch)

`fava`, `bean-check`, and `bean-price` are user tools. The package code does not import them. Under the package role, the ledger repo that installs copeland-ledger declares those tools, not the package.

## Packages with no evidence of use

- `beanquery`: `fava` already depends on `beanquery`. The direct declaration is redundant.
- `keyring` and `rich`: no reference in code, README, or tests.
- `fava-investor`: fava loads this through a `fava-extension` line in the ledger file. The ledger holds no such line. The ledger repo keeps a draft ticket (LE-001) to add it, and all of its criteria stay unchecked. The last `fava-investor` release is 1.0.1 (2025-01-19), it is beta, it holds 15 open issues, and it pulls in `yfinance`. The keep-or-drop decision belongs to the ledger repo.

## The beanprice git pin

- PyPI holds release 2.1.0 (uploaded 2025-10-18).
- `master` sits 7 commits ahead of the `v2.1.0` tag. The commits fix Alpha Vantage rate limiting, remove the iex source, and fix the TSP importer.
- The locked commit `ab9e0cc` is the `master` head as of 2026-12-28.
- A move to PyPI 2.1.0 drops those fixes. The safe move is a git pin to a tag or commit, or a wait for a 2.1.1 release.
- Sources: https://pypi.org/pypi/beanprice/json , https://github.com/beancount/beanprice/compare/v2.1.0...master

## The ofxtools git pin

- Correction: `csingley/ofxtools` is the canonical repo, not a fork. GitHub reports `fork: false`, and the PyPI owner is the same author.
- The latest PyPI release is 1.5.0 (2026-12-27). The project is active, and git tags track the PyPI releases.
- `master` sits 2 commits ahead of the `1.5.0` tag (NYSE business-day fixes).
- The two environments already disagree: the copeland-ledger lock holds 1.1.1 (commit `7758d23`), the ledger repo lock holds 1.1.2 (commit `1ec7d81`). Both stay older than 1.5.0. The floating `@master` pin causes this drift.
- Before the switch, make sure that these imported symbols exist in 1.5.0: `OFX`, `Aggregate`, `OFXTree`, `OFXTypeError`, `OFXTypeWarning`, `STMTTRN`, `CCSTMTRS`, `INVBUY`, `INVSTMTRS`, `INVTRAN`, `SECINFO`, `BUYMF`, `SELLMF`, `MFINFO`, `REINVEST`, `TRANSFER`, `INCOME`.
- The real parse coverage in the test suite is bank-statement only. The investment path (12 of the 17 symbols) is covered by mocked tests. The 1.1.1 to 1.5.0 jump needs an end-to-end investment fixture.
- Sources: https://pypi.org/pypi/ofxtools/json , https://api.github.com/repos/csingley/ofxtools

## Pinning approach

- uv documentation splits the roles: `pyproject.toml` holds broad lower bounds, and the committed `uv.lock` holds the exact installed versions.
- Lower bounds must come from the regenerated `uv.lock` (the versions the code is tested against, e.g. pandas 3.0.6), not from the latest releases. The latest-release list below is reference only.
- Latest stable releases as of 2026-12-28: beancount 3.2.3, beangulp 0.2.0, fava 1.31, click 8.5.1, pandas 3.1.2, pydantic 2.14.4, numpy-financial 1.1.0, pypdf 7.4.2, rich 15.0.0, structlog 26.1.0, PyYAML 6.0.5, beanquery 0.2.0, beanprice 2.1.0, ofxtools 1.5.0.
- `numpy-financial` 1.1.0 needs Python 3.13 or later. The project already requires Python 3.14.
- Sources: https://docs.astral.sh/uv/guides/projects/ and the PyPI JSON API per package.

## Package ownership

The ledger repo installs copeland-ledger as a git dependency. Its own `pyproject.toml` declares exactly three things: `beangrow>=1.0.1`, `copeland-ledger`, and `pyyaml>=6.0.5`.

1. `beangrow` 1.0.1 constrains versions only, never sources. Of the six packages this ticket drops, its only touch is `beanprice>=1.2.1` (it also needs beancount and pandas, which the package keeps).
2. If the package drops `fava`, `fava-investor`, `beanprice`, `beanquery`, `keyring`, and `rich`, the ledger environment loses fava, fava-investor, beanquery, keyring, rich, and their stacks (flask, werkzeug, cheroot, watchfiles; yfinance, tabulate). The ledger repo must declare the tools it still runs.
3. `beanprice` survives through beangrow, but its source flips from the git `@master` pin to the PyPI registry. That move drops the 7 post-release commits. To keep them, the ledger repo declares its own git pin.
4. `beangulp` also disappears (it reaches the environment only through fava). The `beangulp-import` script imports it directly. Add `beangulp` to the package dependencies before dropping fava.
5. The set the package must keep declaring so its two console scripts (`beangulp-import`, `bean-pod`) run in a consumer environment: `beancount`, `beangulp`, `click`, `numpy-financial`, `ofxtools`, `pandas`, `pydantic`, `pypdf`, `structlog`, `pyyaml`.
6. History: `fava`, `keyring`, and `rich` exist since the initial commit. Both git `@master` pins (`ofxtools`, `beanprice`) date to the early commits. `beanprice` entered in the commit "add bean-price"; `fava-investor` entered in "track investment types". The remaining template residue is `description = "Add your description here"` in `pyproject.toml`.
7. README lines that assume the package is the primary environment: L3 (first-person intro), L9 (lists Fava among project packages), L13-22 (env setup as the work environment), L30-34 (`uv sync --all-extras`, a stale flag), L48-51 (run fava), L77 (run bean-check), L98-99 (run bean-price).
8. Packaging status: version 0.1.0 with no version bumps, no git tags, and a single test-only GitHub workflow (no PyPI publish). The hatch config sets `metadata.allow-direct-references = true`, and PyPI rejects direct references by default.

<!-- tickets:approaches -->

The maintainer picked approach A (2026-12-29), with the four calls inside it.

## Overall shape

**A. One PR, stacked commits (picked).** Add the missing deps (`beangulp`, `pyyaml`), drop the six user-facing deps, switch `ofxtools` to the PyPI release, restructure the README for the consumer role, add a clean-install check to CI. One commit per concern, each one green. The consumer breakage is handled by landing the Ledger repo's companion ticket (LE-003) first, not by splitting this PR. Safe because the Ledger lock pins a fixed commit of this repo and changes nothing until the maintainer re-locks.

Rejected alternatives:

- B. Minimal diff: only the dependency swaps and README line removals, no pin style change, no CI guard. Fastest to land, but the undeclared-dependency bug class (yaml, beangulp) can recur silently.
- C. Two stages: installability first, removals and README second. Doubles the review rounds for a change the only consumer absorbs in one re-lock.

## Calls made in approach A

- Pin style: lower bounds at the versions in the regenerated `uv.lock` (e.g. `pandas>=3.0.6`), so the package's own lock always satisfies its metadata; exactness stays in `uv.lock`. uv's documented pattern. Rejected: bare names (unbounded metadata) and `==` pins (hostile to consumers, fights the lockfile).
- ofxtools path: switch straight to PyPI `ofxtools>=1.5.0`. Prove it by running the suite against 1.5.0 and by a new end-to-end investment QFX fixture (the suite covers only the bank path today), plus confirming the 17 imported symbols import. Rejected: pinning the git `1.5.0` tag first, since the tag and the PyPI release are the same code.
- Guard against undeclared deps: a clean-install CI job in the existing workflow. It builds the wheel with `uv build`, installs it into a fresh venv without the dev group, and runs the console scripts (`--help` for both, `identify` against an empty downloads dir, `preview` against a fixture). It executes real imports, so the yaml/beangulp bug class is dead on arrival. Rejected: deptry (a static import scan; its unused-declaration signal is thin for a ten-line list, and that case goes to PR review instead).
- README scope: restructure for the consumer voice. A short "Use it in a ledger repo" section with a minimal consumer `pyproject.toml` example (uv git source), the import workflow kept, the fava/bean-check/bean-price run instructions deleted, the stale `uv sync --all-extras` fixed, the first-person intro rewritten. The template `description` in `pyproject.toml` gets a real one-liner in the same PR.
- Non-goals: no version bump, no PyPI publish, no CI publish step. `allow-direct-references` goes away with both git pins.

## Spec review (2026-12-29)

Passed with fixes, no architectural concern. All five research spot-checks verified (import inventory, beangulp packaging, drop-six edge table, 17 ofxtools symbols, README line refs). Fixes applied: the stale "AGENTS.md template leftover" claim corrected to the real residue (`pyproject.toml` description); AC for the ofxtools jump tightened (suite plus investment fixture); bounds defined as lock versions, not latest releases; ACs added for the clean-install CI job, the regenerated lock, and the hatch flag; the consumer AC split into three testable checks; the beangrow wording scoped to the six dropped packages.

Post-review revision (2026-12-29): the maintainer dropped deptry in favor of the clean-install CI job. Real imports beat a static scan for the bug class this ticket fixes; catching a re-added unused dependency is left to PR review on the ten-line list.
