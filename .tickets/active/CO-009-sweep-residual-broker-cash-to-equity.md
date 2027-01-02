---
id: CO-009
github_issue: 9
github_url: https://github.com/copelco/copeland-ledger/issues/9
last_synced: "2027-01-02T19:38:30.038023+00:00"
synced_hash: 8924705820c098fc9ccad9cd861e8fd77598a2299c9fb4e555a70548a32024fd
title: Sweep residual broker cash to equity
assignee: "@me"
labels:
  - phase/draft
context:
  relates_to: []
---

As a copeland-ledger user, I want the QFX import to sweep the leftover brokerage cash into an equity account, so that the `Cash` sub-account stays at zero and matches the sweep-fund statement.

A DRIP imports as two entries: dividend income into the broker `Cash` sub-account, then a reinvestment that consumes shares times a price rounded to the cent. The two amounts never match exactly, and the residual accumulates in `Cash` (on the order of a few cents per year of DRIPs). The custodian sweeps all cash into its sweep fund, so the true cash balance is zero and the residual is pure rounding.

### To Do

- Add a per-account option (or a global default) for an equity account (e.g. `Equity:Rounding:Imports`) that the import posts the `Cash` residual to, leaving `Cash` at zero after import
- Confirm the sweep-fund position still matches the statement and that the sweep entry itself is not double-posted

## AC

- [ ] After an import, the broker `Cash` sub-account balances to zero with the residual posted to the configured equity account
- [ ] Without the option set, the import behaves exactly as it does today
- [ ] `bean-check` reports no new errors on a ledger with the option enabled
