# copeland-ledger

Importers and tools for a personal beancount ledger. The package provides
the `beangulp-import` and `bean-pod` console scripts; it is installed as a
dependency of a ledger repository, which owns the rest of the environment
(fava, bean-price, ...).

Built on:

- [Beancount](https://beancount.github.io/): Double-Entry Accounting from Text Files
- [Beangulp](https://github.com/beancount/beangulp): Importers framework for Beancount
- [ofxtools](https://github.com/csingley/ofxtools): Python library for working with OFX files

## Use it in a ledger repo

Declare the package in the ledger repo's `pyproject.toml` with a uv git
source, alongside the tools that repo runs itself:

```toml
[project]
dependencies = [
    "copeland-ledger",
    "fava",
]

[tool.uv.sources]
copeland-ledger = { git = "https://github.com/copelco/copeland-ledger.git" }
```

Then set up the environment:

1. Configure your Python environment:

   ```shell
   # example .envrc file if you use direnv
   unset VIRTUAL_ENV
   uv sync --locked
   PATH_add .venv/bin

   export LEDGER_HOME=~/path/to/your/ledger/directory
   ```

2. Install [uv](https://docs.astral.sh/uv/) if you haven't already:

   ```shell
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

3. Create a configuration file for your accounts.

   ```yaml
   # example $LEDGER_HOME/accounts.yaml
   accounts:
     - bean_account: Assets:US:Ally:Checking
       org: Ally
       acctid_suffix: "1111"
   ```

4. Import data using the instructions below.

## Import data

Download files manually to `$LEDGER_HOME/downloads` and verify the data:

```shell
uv run beangulp-import identify
```

Preview the data:

```shell
uv run bean-pod preview transactions.qfx
```

Extract the data:

```shell
uv run beangulp-import extract
```

Archive the data:

```shell
uv run beangulp-import archive
```

All three commands use `$LEDGER_HOME/accounts.yaml`,
`$LEDGER_HOME/downloads`, and `$LEDGER_HOME/documents` by default.
To point them elsewhere, pass a path or a flag.
For example:

```shell
uv run beangulp-import archive path/to/downloads --destination=documents
```

## Helpful Links

- [Getting Started with Beancount](https://beancount.github.io/docs/getting_started_with_beancount.html)
- https://github.com/pwalkr/beancount-utils/
- [SQL queries for Beancount](https://aumayr.github.io/beancount-sql-queries/)
- `SELECT last(date) as last_date, account GROUP BY account ORDER BY last_date DESC;`
- https://plaintextaccounting.org/Mortgages#beancount
- https://www.reddit.com/r/plaintextaccounting/comments/hlbb2q/new_to_ledger_tracking_investments_and_and_loans/
- https://www.reddit.com/r/plaintextaccounting/comments/vd7gmg/how_do_you_handle_the_same_transaction_coming/
