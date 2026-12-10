---
title: "How it decides: the rules behind every fix"
description: "The rules seo-audit-workbook uses to call a page not indexed, competing, thin, a near-copy or losing ranking, with every threshold."
---
# How it decides

Every recommendation in the workbook comes from a rule below, applied to data the tool collected itself. The numbers
in the rules are constants at the top of each module, so you can see and change them.

## The pipeline

```
sitemaps → fetch → extract          every sitemap page, downloaded once, SEO fields pulled out     (sitemap.py, pages.py, extract.py)
text-from-html                      each page's own text, menus and footer removed                  (gsc_files.py, content.py)
links                               every internal link, and the live status of every target        (links.py)
gsc-pull                            Search Console through the API, then loaded into the database   (gsc_api.py, gsc_files.py, live.py)
verify-hosts, outside (optional)    www / non-www / http forms and addresses outside the sitemap   (verify.py, outside.py)
build = clusters → dates → cannibal → workbook → verify-workbook
```

Everything is stored in one SQLite database (`data/<db_name>`), plus CSV files in `data/` that a person can open and read.

## Periods

From `[periods]` in `audit.toml`:

- **before** and **after**: by default, the 18 days before the drop day and the 18 days after it (capped at three days
  ago, because Search Console data is complete after about two to three days).
- **peak** (optional): the best weeks, shown alongside for scale.
- **last_year**: the `after` window one year earlier (seasonality).
- **queries**: a long window, by default from 75 days before the drop to the end of `after`. It holds each page's list
  of searches, which the overlap checks use.

## A page's recommendation (All pages, column A)

The first rule that matches wins (`workbook_rows.recommend`):

1. **Fix now**: the page's title names another page's topic (the main phrase of its `<title>` holds every word of another
   page's slug but not its own). Usually a copied title.
2. **Merge into another page**: a person decided so in `cannibalisation-reviewed.csv`.
3. **Not in Google**: the index status is "Crawled / Discovered - currently not indexed", "URL is unknown to Google",
   "Duplicate, Google chose different canonical" or "Page with redirect".
   - With a live URL Inspection, this becomes **Fix now: not in Google** (High).
   - With only the Page indexing report, it becomes **Check: Google's report says not indexed** (Medium), because the
     report can be a week old.
4. **Keep: another page merges into it**: the page a merge keeps.
5. **Keep and refocus**: the pair was reviewed as "keep both".
6. **Rewrite: thin page**: fewer words of text than `[pages] thin_words` (default 300). Home and list pages (`[pages] hub_paths`),
   pages excluded in the settings, and pages whose page type (the name you gave it in `[pages] page_types`) contains one
   of the words legal, privacy, terms, category, tag, author or contact (any capitals) are never called thin: those pages
   are short on purpose.
7. **Rewrite: near-copy**: 30% or more of its own text is the same as another page's.
8. **New page: too early to judge**: published after `[pages] new_since` (default: 45 days before the drop).
9. **Improve: lost ranking after the drop**: at least 100 views before the drop, and the average position is 10 or more
   places worse after it.
10. **Refresh content**: not updated for over a year, or the title still shows an earlier year.
11. **Review: barely shown in Google**: an article Google showed for no search in any period.
12. **Keep, small fixes**: anything in the "Issues on this page" column (long title, missing description, no H1, missing
    alt text, no `lang`, date problems).
13. **Keep as is**.

## Not in Google: what the checklist row says

For each page a live inspection found not indexed (`checklist.not_indexed`):

- **Never crawled** (Discovered, or unknown to Google): the text is not the problem; Google doesn't yet see the page as
  worth a visit. The fix is links from strong pages: indexed pages in the same topic group, with the most views, that
  don't link to it yet.
- **Thin**: expand it or merge it.
- **Near-copy**: rewrite the parts it shares with the other page, or merge.
- **Mostly template text** (under 60% of its text is its own): add sections only this page can have.
- **Long and original but still left out**: Google judged it less useful than what it shows instead. Read the top 3
  results for its main search and make the page clearly the best answer. If Google crawled it after `update_start`,
  the row names the update.
- The row also says whether the page changed after Google's last crawl, and whether it still had views after the drop
  (if so, the topic has demand and the page is worth fixing).

## Competing pages (keyword cannibalisation)

From Google's data, not word matching (`overlap.cannibal_queries`, `cannibal.py`):

- A search counts as **competing** when it had at least 20 views in the `queries` window and two or more of the site's
  pages each got at least 15% of those views. Brand searches (`brand_words`) are left out.
- Competing searches are rolled up into **pairs** of pages. For each pair:
  - **Page to keep**: the one with clearly more clicks (a gap of 10 or more), otherwise the one with the better average
    position on the shared searches, then the one with more views.
  - **First suggestion**: MERGE when 50% or more of the weaker page's views come from shared searches and both pages are
    articles; DIFFERENTIATE (keep both, refocus) when 20% or more are shared, or one page is a product or landing page;
    WATCH when fewer than 3 searches are shared or the overlap is small.
- A person then reads both pages (titles, H1s, H2 outline, shared searches) and writes the decision into
  `data/cannibalisation-reviewed.csv`. Only reviewed pairs become merge or refocus rows.
- **The merge row checks the decision against fresh data**: views over both windows and position on the shared searches.
  If both favour the kept page, it says so. If they point different ways, or both favour the other page, it says so and
  asks `[team] decider` to confirm. It also lists the H2 sections only the removed page has, the removed page's own
  searches to carry over, and every internal link to change.

## Duplicate text

Each page's text is cut into 5-word pieces (shingles). A piece found on more than max(3, 15% of all pages) pages is template text
(menus, footers, repeated blocks) and is ignored. (On a site of 100 pages that is more than 15 pages; on a small site, more than 3.) Two pages are compared on what is left (Jaccard similarity):

- 30% or more the same: **near-copy**.
- 15–29% the same (non-article pages): **shared template sections**.
- 10% or more the same between articles: **reused text**.

"Text unique to this page" is the share of a page's own pieces found on no other page.

## Dates

`dates.py` puts each page's dates side by side: published and updated (from the structured data), the date printed on the
page, the sitemap's `lastmod`, and Google's last crawl (from the live inspection, else the Page indexing report). It flags:

- Not updated for 12 or 6 months, or a year in the title that has passed (articles).
- The date shown on the page, or the sitemap date, differs from the structured data.
- **Bulk update days**: 10 or more pages "updated" on the same day. That looks like a bulk save, not real edits. The
  checklist compares how those pages fared after the drop with the other articles.
- Updated after Google's last crawl (Google hasn't seen the change yet), or not crawled for 60 days.

## Numbers on a row

- Page numbers come from the page pull for each window. Jump links (`#section`) and copies on the other host (www or not)
  are added to the page.
- Searches per page come from the before/after pull. Google hides rare searches, so they add up to less than the page total.
- `verify-workbook` compares the after-drop views on each row with Google's own total for that page, and fails if a row
  shows fewer.
