# seo-audit-workbook: why did my Google traffic drop?

[![tests](https://github.com/spcaeo/seo-audit-workbook/actions/workflows/test.yml/badge.svg)](https://github.com/spcaeo/seo-audit-workbook/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
[![Docs](https://img.shields.io/badge/docs-website-green)](https://spcaeo.github.io/seo-audit-workbook/)

**A free, open-source SEO audit tool for traffic drops.** Point it at a website, give it the day Google traffic started to fall (a core update, a migration, a redesign), and it hands you **one Excel workbook** that explains what happened and lists exactly what to fix, page by page, **with the evidence on every row**.

It joins three sources most audits keep apart:

1. **A full crawl** of the sitemap: titles, headings, dates, word counts, structured data, internal links, duplicate text.
2. **Google Search Console**, through the official read-only API: clicks, impressions and position per page and per search before and after the drop, plus a **live URL Inspection** of every page.
3. **Live checks**: redirects, www / non-www / http forms, broken internal links, addresses Google knows that are not in the sitemap.

The result is a **Fix checklist** your content team and developer can work through straight away: pages not indexed, pages to merge (keyword cannibalisation), pages to refocus, dead addresses to redirect, thin and near-duplicate pages, misleading "updated" dates, pages that lost ranking. Each row carries its own Google numbers, searches, recommendation, steps, owner and "how to check it is done".

![The Fix checklist: every row with its own Google numbers, searches, recommendation and steps](docs/images/fix.png)
<sub>Sample workbook, made-up site. Build your own with `seo-audit demo`.</sub>

```bash
pip install "seo-audit-workbook[gsc] @ git+https://github.com/spcaeo/seo-audit-workbook"
seo-audit demo --out demo-workbook.xlsx      # a full sample first: made-up site, no Google account needed
```

**Who it is for:** SEO consultants and agencies who need a client-ready traffic-drop audit; in-house teams after a Google core update; developers who want a scriptable, repeatable SEO audit they can re-run in a month to see whether the fixes worked.

## What you get

One `.xlsx` with 15 sheets:

| Sheet | What it shows |
|---|---|
| Read me | A one-page guide for the reader, with the words used explained |
| Why traffic fell | Clicks, times shown and average position for every month Search Console keeps |
| Daily around the drop | Every day around the fall, so the day it started is clear |
| Topic groups | Each topic group's numbers in each period: which topics lost most |
| Action plan | The fix groups in order: priority, why it matters, who, when, effort |
| **Fix checklist** | Every action, one per row, with its own evidence (see below), plus Status, Owner and Done date columns |
| All pages | Every sitemap page: our recommendation and why, its Google numbers, dates, index status and small issues |
| Redirects | Every 301 to add, from → to |
| Competing pages / Competing searches | Pages of the site that Google shows for the same searches (keyword cannibalisation) |
| Duplicate content | Page pairs whose own text (menus and footer left out) is partly the same |
| Internal links | Links to dead pages or to addresses that forward, and what to change them to |
| Address checks / Other URLs in Google | Every address Google knows, and what it does today |
| Google AI answers | How often the site appeared in Google's AI answers (when that data is saved) |

### The Fix checklist

Fix groups, in the order the workbook suggests: pages not in Google's index (checked live), pages to merge, pages to refocus, competitor page sets, dead addresses to redirect, internal links, thin and template pages, honest "updated" dates, mobile page speed, pages that lost ranking, small page fixes, small clean-ups, and what to do after the fixes.

A row from the sample workbook (made-up site):

| Column | Example |
|---|---|
| Page / where | `/blog/research-notes/` |
| Google numbers | Before the drop (2 Mar–19 Mar): 1 click, 41 views, position 6.5 · After the drop (21 Mar–7 Apr): 0 clicks, 8 views, position 22.1 · views -80%, position +15.6 (worse) |
| Searches it shows for | • research notes: 20 @ 6.4 → 4 @ 23.4 … |
| What is wrong today | Live check 9 Apr 2026: 'URL is not on Google' (Crawled - currently not indexed). Nothing technical blocks it … 240 words … linked from 1 indexed page |
| Our recommendation | Too short to be indexed (240 words). Expand it or merge it … Google still showed it 8 times after the drop, so the topic has demand |
| What to do | 1. Decide: expand (600+ words) or merge … 3. Add a link to it from /blog/daily-journal-prompts/; /blog/lecture-notes/ … 4. Request indexing |
| Notes | Where each number came from and when it was checked |

![Action plan: fix groups in order, with why, who, when and effort](docs/images/plan.png)

![Topic groups: which topics lost clicks and ranking after the drop](docs/images/topics.png)

## Rules that keep it honest

- **"Not in Google" only when a live URL Inspection says so** on the day you build. Google's Page indexing report is a snapshot that can be a week old; in real use, pages it listed as "not indexed" were already back in Google. Without a live check, a page is marked "Check: Google's report says not indexed", never "Fix now".
- **Every number comes from a pull or a crawl**, never typed in. Decisions a person made by reading pages (which page to keep in a merge) come from a CSV you write, and the row says so.
- **When the data disagrees with a decision, the row says so.** For example, if the page you chose to keep gets fewer views and ranks worse than the one you would remove, the row says "the data favours the other page: <decider> to confirm".
- **`verify-workbook` reads the finished file back** and fails (exit code 1) if: a "not indexed" row lacks a live check; a page found in Google is marked "not in Google"; the after-drop views on a row are below Google's own total for that page; or a row has no recommendation or steps. `build` always ends with it.

## Quick start on a real site

You need Python 3.11+ and read access to the site's Search Console property.

```bash
pip install "seo-audit-workbook[gsc] @ git+https://github.com/spcaeo/seo-audit-workbook"
mkdir -p audits/example.com && cd audits/example.com   # one folder per site
seo-audit init --site https://www.example.com          # writes audit.toml
#  edit audit.toml: set [periods] drop_date (the day traffic started to fall),
#  [gsc] property and credentials, and the topic groups (see below)

seo-audit all                 # read the sitemaps, download every page once, extract SEO fields
seo-audit text-from-html      # page text for the duplicate checks (no new download)
seo-audit links               # internal links + live status of every target
seo-audit gsc-pull            # Search Console via the official API: traffic, searches, live URL Inspection
seo-audit verify-hosts        # optional: www / non-www / http forms, checked live
seo-audit outside             # optional: addresses Google knows that are not in the sitemap
seo-audit build --out "example.com - SEO audit.xlsx"    # analyse, write the workbook, check it (PASS x4)
```

Then read the "Competing pages" sheet and the cannibalisation CSVs, decide which pairs to merge or refocus, write them into `data/cannibalisation-reviewed.csv`, and run `build` again. See [docs/data-files.md](docs/data-files.md) for the hand-written inputs.

The URL Inspection API allows about 2,000 checks per property per day. `gsc-pull` stops cleanly at the limit and carries on where it left off when you run it again the next day.

## Settings: `audit.toml`

Only `[site] url` and `[periods] drop_date` are required. Everything else has a default. The full list, with comments, is in [audit.example.toml](audit.example.toml). The main ones:

| Setting | What it does |
|---|---|
| `[site] url`, `sitemap`, `brand_words` | The site; brand searches are left out of the overlap checks |
| `[gsc] property`, `credentials` | `sc-domain:example.com` or a URL-prefix property; a service-account or OAuth client JSON |
| `[periods] drop_date` | The day traffic started to fall. The two 18-day windows either side are worked out from it, unless you set `before` / `after` yourself; `peak` and `last_year` are optional extra columns |
| `[pages] article_prefixes`, `hub_paths`, `page_types` | Which folders hold articles, which pages are list pages, what to call each page type |
| `[team]` | The names in the Who column, who confirms decisions, the CMS and where redirects are added |
| `[[clusters]]` | Topic groups: regex rules on the page path, first match wins |

## Search Console access

`gsc-pull` uses only the read-only scope (`webmasters.readonly`). It never submits a sitemap or requests indexing. Two ways to sign in:

- **Service account** (good for agencies and repeated runs): create one in Google Cloud, enable the Search Console API, and add its email as a *Restricted* user on the property.
- **OAuth client** (your own Google account): create a "Desktop app" OAuth client. The first run opens a browser to sign in, and the token is saved in `data/gsc-token.json` (mode 600).

Step-by-step: [docs/search-console.md](docs/search-console.md). Some Search Console reports have no API: Page indexing, Core Web Vitals, AI answers and Crawl stats. You can save those by hand as JSON and they will be used too ([docs/data-files.md](docs/data-files.md)).

## Commands

```
seo-audit init --site URL        write audit.toml for a new site
seo-audit demo --out FILE        sample workbook from a made-up site
seo-audit all                    sitemaps + fetch + extract
seo-audit text-from-html | links | gsc-pull | verify-hosts | outside | verify-wayback | content
seo-audit build --out FILE       clusters + dates + cannibal + workbook + verify-workbook
seo-audit clusters | dates | cannibal | workbook --out F | verify-workbook --out F | summary
seo-audit gsc-load-all | gsc-load-live --file F | gsc-load-index --file F
```

`seo-audit --help` explains each one. Run commands from the site's folder, or pass `--config path/to/audit.toml`.

## How it decides

[docs/how-it-works.md](docs/how-it-works.md) explains each rule: how a page gets its recommendation, how competing pages are found (Google showing two of your pages for the same searches), how the page to keep is chosen, what counts as thin or a near-copy, how bulk "updated" dates are spotted, and why the live check always wins over the report.

## Data and privacy

- Everything stays on your computer: a SQLite database and CSV/JSON files in the site's `data/` folder. Keep that folder out of git (the `.gitignore` here does).
- Network calls go only to: the site itself (polite, a few at a time; saved copies are reused); Google's Search Console API (`gsc-pull`), plus Google's sign-in and token addresses (`accounts.google.com`, `oauth2.googleapis.com`) when `gsc-pull` signs you in with an OAuth client; the Internet Archive (`verify-wayback`, optional); and `r.jina.ai` for the optional `content` command (sends page addresses to a third-party reader; `text-from-html` needs no third party).
- The crawl identifies itself as `Mozilla/5.0 (compatible; seo-audit/1.0)`, and each page is fetched once. The live link and address checks (`links`, `verify-hosts`, `outside`) send a normal browser user agent instead, so they see what a visitor sees.

## FAQ

**Why did my Google traffic drop?** Usually one of a few things, and the workbook tells them apart with data. It may be
a Google core update (rankings fall across whole topic groups, while brand searches hold up). Pages may have dropped out
of Google's index. Several of your own pages may compete for the same searches. Pages may be thin or near-duplicates.
Or something technical broke: redirects, dead pages, internal links. The "Why traffic fell", "Daily around the drop"
and "Topic groups" sheets show when and where traffic fell. The Fix checklist says what to do about it.

**How do I find keyword cannibalisation with Google Search Console?** The tool counts a search as competing when two or
more of your pages each got at least 15% of its impressions. It then rolls those searches up into page pairs and
suggests which page to keep and whether to merge or refocus. See [how it decides](docs/how-it-works.md).

**How do I check which pages are not indexed?** `seo-audit gsc-pull` runs Google's URL Inspection API on every sitemap
page (about 2,000 a day per property; it picks up where it left off the next day). A page is only marked "not in Google"
when that live check says so, never from the Page indexing report alone, which can be a week old.

**Does it need a paid SEO tool or API key?** No. It uses your own Search Console access (free) and reads your site
directly. No third-party SEO data provider is involved.

**Is it safe to run on a client's Search Console?** It asks only for the read-only scope (`webmasters.readonly`). It
never requests indexing, submits sitemaps or changes settings. Data stays on your computer.

**Can I use it for an audit that isn't about a drop?** Yes. Set `drop_date` to the day a change went live (a migration,
a redesign, a batch of new content) and the workbook compares the weeks before and after it.

**Does it work with WordPress, Webflow, Shopify, Next.js…?** Yes. It works from the sitemap and the public pages, so the
CMS doesn't matter. Name your CMS in `[team] cms`, and the steps will say where to make each change.

## Development

```bash
git clone https://github.com/spcaeo/seo-audit-workbook && cd seo-audit-workbook
make setup        # pip install -e ".[gsc]" and run the tests
make demo
```

Tests use a made-up site (`tests/audit.test.toml`) and never touch the network. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

MIT. See [LICENSE](LICENSE).
