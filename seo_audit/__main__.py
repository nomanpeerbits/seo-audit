"""seo-audit: why Google traffic fell, and an evidence-backed fix checklist, as one Excel workbook.

Run every command from the folder that holds the site's audit.toml (or pass --config <file>).

Start
  init --site URL          write audit.toml for a new site in this folder (then set [periods] drop_date)
  demo --out FILE          build a sample workbook from a made-up site (no network, no Google account)

Collect
  all      [--sitemap N]   read the sitemap tree, download every page once (reuses saved copies), extract SEO fields
  sitemaps                 read the sitemap tree into the database
  fetch    [--sitemap N]   download the pages listed in sitemap N ('all' = every sitemap)
  extract  [--sitemap N]   pull SEO fields from the saved pages (no network)
  text-from-html           page text from the HTML the crawl saved (no new fetch)
  links                    internal links from saved HTML + live status of every target
  gsc-pull                 Search Console through the official API (read-only): traffic, searches, URL Inspection
  verify-hosts             check live: the other host (www or not), http and duplicate addresses
  outside                  every address Google knows that is not in the sitemap, checked live
  verify-wayback           what the Internet Archive saw on the other host and [site] other_hosts before the drop
  content  [--urls F]      read the main text of pages through r.jina.ai (optional; text-from-html needs no third party)

Analyse and build
  build    --out FILE      clusters + dates + cannibal + workbook + verify-workbook, in that order
  clusters                 put every page in one topic group ([[clusters]] in audit.toml)
  dates                    per-page dates + date problems -> data/page-dates.csv, data/date-issues.csv
  cannibal                 pages competing for the same searches -> data/cannibalisation-*.csv, data/wrong-titles.csv
  workbook --out FILE      the workbook (.xlsx) from all verified data
  verify-workbook --out F  read the workbook back and check it against the data (exit code 1 on any FAIL)
  summary                  counts per sitemap and section, and the top issues

Load files saved by hand (docs/data-files.md)
  gsc-load-all             every known file in data/gsc/
  gsc-load-live --file F   live checks (URL Inspection + searches before/after the drop)
  gsc-load-index --file F  Page indexing report export (index status + last crawl per URL)
"""
import argparse
import os
import sys
from pathlib import Path

COMMANDS = ["init", "demo", "all", "sitemaps", "fetch", "extract", "text-from-html", "links", "gsc-pull", "verify-hosts",
            "outside", "verify-wayback", "content", "build", "clusters", "dates", "cannibal", "workbook", "verify-workbook",
            "summary", "gsc-load-all", "gsc-load-live", "gsc-load-index"]


def summary(conn, name):
    print(f"\n{name}: sitemap tree")
    for r in conn.execute("SELECT * FROM v_sitemap_tree"):
        print(f"  {'  ' * r['level']}{r['name']}  {r['kind']}  {r['child_count']} entries")
    print("\nPages by sitemap and section:")
    rows = conn.execute("SELECT * FROM v_section_summary").fetchall()
    if rows:
        keys = rows[0].keys()
        print("  " + " | ".join(keys))
        for r in rows:
            print("  " + " | ".join(str(r[k]) for k in keys))
    print("\nTop issues:")
    counts = {}
    for (issues,) in conn.execute("SELECT issues FROM pages WHERE issues IS NOT NULL"):
        for i in issues.split(","):
            key = i.split(":")[0]
            counts[key] = counts.get(key, 0) + 1
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {v:6d}  {k}")


def init(site_url, folder):
    """Write audit.toml for a new site from audit.example.toml, with the address filled in."""
    from urllib.parse import urlsplit
    target = folder / "audit.toml"
    if target.exists():
        sys.exit(f"{target} already exists; edit it instead.")
    url = site_url.rstrip("/")
    if "://" not in url:
        url = "https://" + url
    host = urlsplit(url).hostname or ""
    bare = host.removeprefix("www.")
    name = bare.split(".")[0].capitalize()
    text = (Path(__file__).resolve().parent / "audit.example.toml").read_text(encoding="utf-8")
    text = (text.replace('name = "Example"', f'name = "{name}"')
                .replace("https://example.com/sitemap.xml", f"{url}/sitemap.xml")
                .replace('url = "https://example.com"', f'url = "{url}"')
                .replace('brand_words = ["example"]', f'brand_words = ["{bare.split(".")[0]}"]')
                .replace('"sc-domain:example.com"', f'"sc-domain:{bare}"'))
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target}\nNext: open it and set [periods] drop_date (the day traffic started to fall), [gsc] "
          "credentials, and the topic groups. Then run: seo-audit all")


PLAIN_ERRORS = ("InputError", "GscError", "ApiError", "QuotaExceeded")   # errors whose message says what to fix


def main(argv=None):
    try:
        return _main(argv)
    except Exception as e:                      # a known input or Search Console problem: say it plainly, no traceback
        if any(c.__name__ in PLAIN_ERRORS for c in type(e).__mro__):   # subclasses too (SignInExpired, ...)
            kind = "Search Console problem" if any(c.__name__ == "GscError" for c in type(e).__mro__) else "Input problem"
            sys.exit(f"{kind}: {e}")
        raise


def _main(argv=None):
    sys.stdout.reconfigure(line_buffering=True)  # progress shows up in log files as it happens
    p = argparse.ArgumentParser(prog="seo-audit", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("command", choices=COMMANDS, metavar="command")
    p.add_argument("--config", help="the site's audit.toml (default: ./audit.toml)")
    p.add_argument("--site", help="init: the site's main address, e.g. https://www.example.com")
    p.add_argument("--sitemap", default="all", help="child sitemap name, or 'all'")
    p.add_argument("--db", help="database file (default: data/<db_name> next to audit.toml)")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--refresh", action="store_true", help="download again even if a saved copy exists")
    p.add_argument("--drop-html", action="store_true",
                   help="throw away the saved page copies after extracting (default: keep them, so text and "
                        "duplicate checks never fetch a page twice)")
    p.add_argument("--limit", type=int, help="only the first N URLs (fetch, verify-hosts, content) or inspections (gsc-pull)")
    p.add_argument("--urls", help="content: a CSV with a 'url' column")
    p.add_argument("--out", help="workbook / build / verify-workbook / demo: path of the .xlsx")
    p.add_argument("--file", help="gsc-load*: the JSON file to load")
    p.add_argument("--credentials", help="gsc-pull: service-account or OAuth client JSON (default: [gsc] credentials)")
    p.add_argument("--no-inspect", action="store_true", help="gsc-pull: skip URL Inspection (traffic and searches only)")
    a = p.parse_args(argv)

    if a.command == "init":
        if not a.site:
            sys.exit("init needs --site, e.g. seo-audit init --site https://www.example.com")
        return init(a.site, Path.cwd())
    if a.command == "demo":
        from .demo import run as demo_run
        sys.exit(1 if demo_run(Path(a.out or "demo-workbook.xlsx").resolve()) else 0)
    if a.config:
        os.environ["SEO_AUDIT_CONFIG"] = str(Path(a.config).resolve())

    from . import site as S                     # reads the settings; must come after --config
    if not S.CONFIGURED:
        sys.exit("No audit.toml here. Run 'seo-audit init --site <url>' first, or pass --config <file>.")
    if S.AFTER_INCOMPLETE and a.command in ("gsc-pull", "workbook", "build"):
        wait = S.fmt_day(S.AFTER[1] + S.timedelta(days=3))
        msg = (f"The 18 days after the drop run to {S.fmt_day(S.AFTER[1])}, but Search Console only has complete data up "
               f"to about {S.fmt_day(S._complete)}. Wait until {wait}")
        if S._complete > S.AFTER[0]:            # a shorter window is possible today
            msg += f', or set a shorter window in audit.toml: [periods] after = ["{S.AFTER[0]}", "{S._complete}"]'
        sys.exit(msg + ".")
    from .db import DEFAULT_DB, connect
    data_dir = S.DATA_DIR
    conn = connect(a.db or DEFAULT_DB)
    name = None if a.sitemap == "all" else a.sitemap
    out = a.out or str(data_dir / f"{S.HOST} - SEO audit.xlsx")

    if a.command in ("sitemaps", "all"):
        from .sitemap import crawl_sitemaps
        crawl_sitemaps(conn, S.ROOT_SITEMAP)
    if a.command in ("fetch", "extract", "all"):
        from .pages import drop_html_copies, extract_pages, fetch_pages, urls_for
        items = urls_for(conn, name)
        if not items:
            sys.exit("No URLs found. Run 'sitemaps' first.")
        if a.limit:
            items = items[: a.limit]
        if a.command in ("fetch", "all"):
            fetch_pages(conn, [i["loc"] for i in items], workers=a.workers, refresh=a.refresh)
        if a.command in ("extract", "all"):
            extract_pages(conn, items)
            if a.drop_html:
                drop_html_copies(conn)
    if a.command == "gsc-pull":
        from .gsc_api import pull_all, session
        from .gsc_files import load_all
        from .live import load_live
        gsc_dir = data_dir / "gsc"
        gsc_dir.mkdir(parents=True, exist_ok=True)
        urls = [] if a.no_inspect else [u for (u,) in conn.execute(
            "SELECT url FROM pages WHERE http_status = 200 OR http_status IS NULL ORDER BY url")]
        if not urls and not a.no_inspect:
            print("No crawled pages yet, so no URL Inspection this time (run 'seo-audit all' first).")
        print(pull_all(session(a.credentials), gsc_dir, inspect_urls=urls, limit=a.limit))
        load_all(conn, gsc_dir)
        checks = sorted(gsc_dir.glob("checks-*.json"))
        if checks:
            load_live(conn, checks[-1])
    if a.command == "gsc-load-index":
        from .dates import load_index_json
        print(f"loaded index status for {load_index_json(conn, a.file)} URLs")
    if a.command == "gsc-load-all":
        from .gsc_files import load_all
        load_all(conn, data_dir / "gsc")
    if a.command == "gsc-load-live":
        from .live import load_live
        load_live(conn, a.file)
    if a.command == "text-from-html":
        from .gsc_files import text_from_html
        text_from_html(conn)
    if a.command == "links":
        from .links import check_targets, extract_links, write_issues
        extract_links(conn)
        check_targets(conn)
        print(f"wrote {write_issues(conn, data_dir)} problem targets to {data_dir / 'internal-link-issues.csv'}")
    if a.command in ("clusters", "build"):
        from .clusters import tag_clusters
        tag_clusters(conn)
    if a.command in ("dates", "build"):
        from .dates import write_csvs
        pages, issues, bulk = write_csvs(conn, data_dir)
        print(f"wrote {pages} pages to page-dates.csv and {issues} date issues to date-issues.csv in {data_dir}")
        print("bulk update days:", ", ".join(f"{d} ({n})" for d, n in sorted(bulk.items())) or "none")
    if a.command in ("cannibal", "build"):
        from .cannibal import run as cannibal_run, wrong_titles
        cannibal_run(conn, data_dir)
        wrong_titles(conn, data_dir)
    if a.command in ("workbook", "build"):
        from .workbook import build
        build(conn, data_dir, out)
    if a.command in ("verify-workbook", "build"):
        from .verify_workbook import run as verify_run
        sys.exit(1 if verify_run(conn, out) else 0)
    if a.command == "outside":
        from .outside import run as outside_run
        outside_run(conn, data_dir)
    if a.command == "verify-hosts":
        from collections import Counter
        from .verify import verify_hosts
        rows, path = verify_hosts(conn, data_dir, limit=a.limit)
        for v, n in Counter(r["verdict"] for r in rows).most_common():
            print(f"  {n:5d}  {v}")
        print(f"wrote {path}")
    if a.command == "verify-wayback":
        from collections import Counter
        from .verify import verify_wayback
        rows, path = verify_wayback(data_dir)
        print(Counter((r["host"], r["status"]) for r in rows).most_common(), f"wrote {path}")
    if a.command == "content":
        from .content import focus_urls, read_texts
        urls = focus_urls(conn, extra_file=a.urls)[: a.limit or None]
        read_texts(conn, urls, refresh=a.refresh)
    if a.command in ("summary", "all", "extract"):
        summary(conn, S.NAME)


if __name__ == "__main__":
    main()
