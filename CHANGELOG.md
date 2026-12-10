# Changelog

## 0.1.0 (2026-12-04)

First public release.

- One settings file per site (`audit.toml`): site, comparison windows around the drop, team names, page types, topic groups.
- `gsc-pull`: Search Console through the official, read-only API: daily totals, pages and searches per period, every
  search per page before and after the drop, and live URL Inspection (resumes across days at the quota).
- The workbook: 15 sheets, with a Fix checklist where every row carries its own numbers, searches, recommendation, steps
  and notes.
- `verify-workbook`: reads the finished file back and checks it against the data; `build` runs everything in order.
- `init` for a new site, and `demo` for a sample workbook from a made-up site.
