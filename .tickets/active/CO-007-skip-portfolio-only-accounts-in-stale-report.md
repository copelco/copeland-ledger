---
id: CO-007
github_issue: 7
github_url: https://github.com/copelco/copeland-ledger/issues/7
last_synced: "2027-01-02T19:37:23.772646+00:00"
synced_hash: 4de5c81f51b5e9292b083150419de1e887cb1b9d73c2928d386c71520ffde1e1
title: Skip portfolio-only accounts in stale report
type: Bug
assignee: "@me"
labels:
  - phase/draft
context:
  relates_to: []
---

As a copeland-ledger user, I want `beangulp-import stale` to skip portfolio-only accounts, so that the report lists only the accounts that receive a statement.

`accounts.yaml` lists parent brokerage accounts with no `acctid_suffix` so the portfolio export can count their `Cash` sub-accounts. The stale report treats those entries as statement accounts and flags them STALE with no data. The alarm repeats every run and points at an account that has no statement to import.

### To Do

- Skip accounts without an `acctid_suffix` in the stale report (the portfolio report keeps using them)
- Confirm the stale report still rolls sub-account activity up to the statement accounts that remain

## AC

- [ ] An account entry with no `acctid_suffix` produces no row in the stale report
- [ ] Accounts with an `acctid_suffix` report as before, including sub-account rollup and balance-assertion dates
- [ ] `beangulp-import portfolio` output is unchanged
