---
title: "Data files: what the tool reads and writes"
description: "Every file seo-audit-workbook writes from Search Console and every hand-written input, with its exact format."
---
# Data files

Everything lives in the site's `data/` folder (`data_dir` in `audit.toml`). Keep it out of git: it holds the site's
Search Console data.

## Written by `seo-audit gsc-pull` (data/gsc/)

`gsc-pull` writes these files and loads them; `gsc-load-all` and `gsc-load-live` load them again. The newest file of each
kind wins. Dates are `YYYY-MM-DD`. `c` = clicks, `i` = impressions (views), `ctr`, `p` = average position.

| File | Shape |
|---|---|
| `daily-<date>.json` | `{"pulled": ..., "all": [{"d", "c", "i", "ctr", "p"}, ...], "<focus country>": [...]}`: about 16 months, one row per day |
| `pages-<date>.json` | `{"pulled", "windows": {"<period>": {"start", "end", "rows": [{"u": url, "c", "i", "ctr", "p"}]}}}`: every page per period |
| `queries-<date>.json` | Same shape, rows `{"q": search, ...}`: the site's searches per period |
| `page-queries-<date>.json` | `{"pulled", "site", "period": "queries", "start", "end", "pages": {"<url or path>": [{"q", "c", "i", "p"}]}}` |
| `checks-<date>.json` | `{"insp": {...}, "perf": {...}}`, described below |

`checks-<date>.json`:

```json
{
  "insp": {
    "https://www.example.com/blog/a/": {
      "fields": {"verdict": "URL is not on Google", "coverage": "Page is not indexed: Crawled - currently not indexed",
                 "last_crawl": "4 Apr 2026, 07:15:00 UTC", "last_crawl_date": "2026-04-04", "crawled_as": "Googlebot smartphone",
                 "crawl_allowed": "Yes", "page_fetch": "Successful", "indexing_allowed": "Yes",
                 "user_canonical": "...", "google_canonical": "...", "referring_pages": "...", "sitemaps": "..."},
      "at": "2026-04-09T12:00:00Z"}
  },
  "perf": {
    "https://www.example.com/blog/a/|before": {"totals": [2, 150, 8.5], "rows": [["a search", 1, 90, 6.9]], "at": "..."},
    "https://www.example.com/blog/a/|after": {"totals": [0, 240, 9.9], "rows": [["a search", 0, 35, 9.4]], "at": "..."}
  }
}
```

`verdict` is one of: "URL is on Google", "URL is on Google, but has issues", "URL is not on Google", "URL is unknown to Google".
An inspection that failed is stored as `{"err": "...", "at": ...}` and is retried on the next run.

## Saved by hand (reports with no API)

All optional. Put them in `data/gsc/` unless noted, and run `seo-audit gsc-load-all` (or `gsc-load-index`).

| File | Shape | Used for |
|---|---|---|
| `index-status-<date>.json` (load with `gsc-load-index --file`) | `{"pulled", "report_updated": "<the report's own date>", "groups": {"Indexed": [[url, unix_seconds_last_crawl], ...], "Crawled - currently not indexed": [...], ...}}` | Index status and last crawl for pages without a live inspection |
| `genai-report-<date>.json` | `{"pulled", "daily": [{"d", "c", "i", "ctr"}], "pages": {"<period>": {"start", "end", "rows": [{"u", "c", "i", "ctr"}]}}}` | The "Google AI answers" sheet |
| `crawl-stats-<date>.json` | `{"pulled", "all_hosts_daily": [{"d", "req", "ms"}], "host_daily": {"<host>": [...]}, "other_host_200_examples": [[url, day], ...]}` | `verify-hosts` also checks addresses Google crawled on the other host |
| `manual-checks-<date>.json` | `{"page_indexing": {"last_update": "<the date Google shows as the report's last update>"}}` (other keys are ignored) | Only the "as of" date shown next to index status taken from the Page indexing report. It is used when the `index-status-<date>.json` file has no `report_updated`. The newest file that has a date wins |
| `data/core-web-vitals.json` | `{"updated", "issue": "LCP longer than 2.5 s", "mobile": {"good", "needs_improvement", "poor"}, "desktop": {...}}` | The "Mobile page speed" row |

## Written by a person (data/)

These hold decisions only a person can make after reading the pages. The tool never invents them, and every row built
from one says it was decided by hand.

**`cannibalisation-reviewed.csv`**: the competing pairs you read, and what to do with each.

| Column | Example |
|---|---|
| `keep_page` | `/blog/zettelkasten-method/` |
| `other_page` | `/blog/zettelkasten-for-beginners/` |
| `reviewed_action` | `MERGE (301 other -> keep)`, or anything else (for example `DIFFERENTIATE`) for "keep both, refocus" |
| `why (read: titles, H1, H2 outline, shared searches)` | One sentence: what you saw and which page owns which searches |
| `shared_searches`, `keep_pos_on_shared`, `other_pos_on_shared`, `shared_search_impressions`, `other_page_impressions` | Copied from `cannibalisation-pairs.csv`; used only when no before/after searches exist |

**`dead-redirects.csv`**: `from,to,why`. A dead address Google still shows or the site still links to, and the closest
live page (check that it answers 200).

**`extra-fixes.csv`** (competitor page sets: each row also shows the totals of the topic groups whose name starts with
"competitor", "comparison" or "alternative", or contains " vs ") and **`cleanup-fixes.csv`** (small technical clean-ups): `priority,where,wrong,todo,who,check`.
`priority` is High / Medium / Low. `who` is a key from `[team]` (or one of its names; anything else stops the build
with the file, row and allowed keys): `dev`, `content`, `owner` or `srv`. In `todo`, write `\n`
between steps.

**`readme-text.json`**: `{"in_short": "...", "data_note": "..."}`, the two sentences at the top of the Read me sheet. Write
them last, from the numbers in the workbook.

## Written by the tool (data/)

`page-dates.csv`, `date-issues.csv` (dates), `cannibalisation-pairs.csv`, `cannibalisation-queries.csv`, `wrong-titles.csv`
(cannibal), `internal-link-issues.csv` (links), `verify-hosts.csv`, `gsc-pages-outside-sitemap.csv`, `verify-wayback.csv`.
They are working files: open them to see the full lists behind the workbook.
