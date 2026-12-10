---
title: "Search Console access: service account or sign-in"
description: "Give seo-audit-workbook read-only access to Google Search Console with a service account or OAuth sign-in, and what each pull reads."
---
# Search Console access

`seo-audit gsc-pull` reads the site's data through Google's official Search Console API, with the read-only scope
`https://www.googleapis.com/auth/webmasters.readonly`. It calls only two endpoints, and both only read:

- `searchAnalytics/query`: clicks, views (impressions) and position by day, page and search.
- `urlInspection/index:inspect`: Google's live answer for one page (indexed or not, last crawl, canonical).

It never submits a sitemap, requests indexing or changes anything in Search Console.

Install the extras first: `pip install "seo-audit-workbook[gsc]"` (google-auth, google-auth-oauthlib, requests).

## Option A: a service account (best for repeated runs and agencies)

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project (or pick one) and enable
   **Google Search Console API** (APIs & Services → Library).
2. IAM & Admin → Service accounts → **Create service account**. Then Keys → Add key → **JSON**. Save the file outside
   any git folder, readable only by you (`chmod 600`).
3. In Search Console, open the property → Settings → **Users and permissions** → Add user. Paste the service account's
   email (`name@project.iam.gserviceaccount.com`) and choose **Restricted**.
4. In `audit.toml`: `[gsc] credentials = "/path/to/key.json"`, or set `GOOGLE_APPLICATION_CREDENTIALS`.

One service account can read many sites: add it as a user on each property.

## Option B: an OAuth client (sign in as yourself)

1. Same project and API as above. APIs & Services → Credentials → Create credentials → **OAuth client ID** → type
   **Desktop app**. Download the JSON.
2. Point `[gsc] credentials` at that file. The first `gsc-pull` opens a browser to sign in and asks only for read access.
   The sign-in is saved to `data/gsc-token.json` (mode 600) and refreshed when it expires. Delete that file to sign out.

## The property

`[gsc] property` is the property exactly as Search Console names it:

- a domain property: `sc-domain:example.com` (covers www, non-www, http and every subdomain);
- a URL-prefix property: `https://www.example.com/` (with the trailing slash).

## What a pull does

```
seo-audit gsc-pull              # everything; URL Inspection for every crawled sitemap page
seo-audit gsc-pull --limit 200  # at most 200 inspections this run
seo-audit gsc-pull --no-inspect # traffic and searches only
```

1. Daily totals for about 16 months (plus `[gsc] focus_country`, if set).
2. Every page and every search for each period in `[periods]`.
3. The searches behind each page over the long `queries` window (for the overlap checks).
4. Every search per page before and after the drop, with each page's exact totals.
5. A live URL Inspection for each crawled sitemap page.

The files are written to `data/gsc/` ([data-files.md](data-files.md)) and loaded into the database straight away.

## Limits

- Search analytics returns up to 25,000 rows per request; the pull pages through all of them.
- URL Inspection allows about **2,000 checks per property per day** and 600 per minute. When the quota is used up, the
  run stops cleanly, saves what it has and says how many pages are left. Run it again the next day; pages checked
  recently are skipped.
- Google hides rare searches (anonymised queries), so a page's searches add up to less than its total. The workbook
  says so in its notes.

## Reports with no API

Page indexing (the whole-site report), Core Web Vitals, Crawl stats and the AI answers numbers are only in the web
interface. If you want them in the workbook, save them by hand in the formats in [data-files.md](data-files.md). The live
URL Inspection replaces the Page indexing report for every page it covers.
