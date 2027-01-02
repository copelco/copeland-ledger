---
id: CO-010
github_issue: 10
github_url: https://github.com/copelco/copeland-ledger/issues/10
last_synced: "2027-01-02T19:38:32.748636+00:00"
synced_hash: 03cb5f9ef709c2055ecb2f397350cbb004fca000a1d43999c8a87ae787252e5b
title: Classify QFX capital gains distributions
type: Bug
assignee: "@me"
labels:
  - phase/draft
context:
  relates_to: []
---

As a copeland-ledger user, I want QFX imports to post capital gains distributions to the capital gain income accounts, so that dividend income and long-term and short-term capital gains are reported separately and correctly for tax purposes.

Brokerage QFX files may mark fund distribution as `DIV` or `MISC` and carry the kind only in the memo text ("Long-Term Capital Gains Distribution", "Reinvestment of a Short-Term Capital Gains Distribution"). The QFX transform emits only `DIVIDEND` and `MISC`, so the importer's existing `CGLONG` / `CGSHORT` to `CapitalGain:Long` / `CapitalGain:Short` mapping is never reached, and capital gains distributions land in `Dividend:{ticker}`.

### To Do

- Detect long-term and short-term capital gains distributions from the QFX memo in the transform and emit `CGLONG` / `CGSHORT`, so the existing importer mapping posts them to `CapitalGain:Long:{ticker}` and `CapitalGain:Short:{ticker}`
- Keep plain dividend lines posting to `Dividend:{ticker}` exactly as today

## AC

- [ ] A QFX distribution line whose memo says "Long-Term Capital Gains Distribution" posts to `Income:...:CapitalGain:Long:{ticker}`
- [ ] A line whose memo says "Short-Term Capital Gains Distribution" posts to `Income:...:CapitalGain:Short:{ticker}`
- [ ] Ordinary dividend lines still post to `Dividend:{ticker}` and re-running the import remains a no-op

### Notes

Follow-up in the Ledger repo (not this one): a one-time reclass of already-imported entries from the dividend accounts to the matching `CapitalGain:*` accounts.
