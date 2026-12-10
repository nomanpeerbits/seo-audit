"""Every address Google knows (Performance pages, Page indexing report) that is NOT in the sitemap, checked live.

    python3 -m seo_audit outside      # -> data/gsc-pages-outside-sitemap.csv

Jump links (#section) count as their page and are left out. For each address: what kind it is (page, .md / .txt
copy, other host, file), what Google did with it (index status, clicks and views per period), and what the live
site answers today (first status, every hop, final status), as a normal browser.
"""
import csv
import re
import time
from collections import defaultdict

from .site import SITE
from .verify import trace

FIELDS = ["url", "kind", "google_index_status", "windows", "clicks_5windows", "impressions_5windows",
          "first_status", "hops", "final_status", "final_url", "final_canonical", "x_robots_tag", "content_type"]


def kind_of(url):
    path = url.split("?")[0]
    if not url.startswith(SITE + "/"):
        return "other host"
    if path.endswith(".md"):
        return ".md copy"
    if path.endswith(".txt"):
        return ".txt copy"
    if "/_next/" in path or "/cdn-cgi/" in path or "/wp-includes/" in path or "/wp-content/" in path:
        return "site file"
    if re.search(r"\.(png|jpe?g|webp|gif|svg|pdf|css|js)$", path):
        return "image or file"
    if "?" in url:
        return "page with ?parameters"
    return "page"


def run(conn, data_dir, gap=0.3, log=print):
    sitemap = {u for (u,) in conn.execute("SELECT url FROM pages")}
    seen = defaultdict(lambda: {"windows": set(), "c": 0, "i": 0, "status": ""})
    for u, period, c, i in conn.execute("SELECT url, period, clicks, impressions FROM gsc_page_metrics"):
        u = u.split("#")[0]
        if u in sitemap:
            continue
        s = seen[u]
        s["windows"].add(period)
        s["c"] += c or 0
        s["i"] += i or 0
    for u, st in conn.execute("SELECT url, status FROM gsc_index_status"):
        if u not in sitemap:
            seen[u]["status"] = st
    rows = []
    for n, (u, s) in enumerate(sorted(seen.items(), key=lambda x: -x[1]["i"]), 1):
        hops, canon, _robots = trace(u, "browser")
        first, last = hops[0], hops[-1]
        rows.append({"url": u, "kind": kind_of(u), "google_index_status": s["status"],
                     "windows": ",".join(sorted(s["windows"])), "clicks_5windows": s["c"], "impressions_5windows": s["i"],
                     "first_status": first[0], "hops": len(hops) - 1, "final_status": last[0], "final_url": last[1],
                     "final_canonical": canon, "x_robots_tag": last[2].get("x-robots-tag", ""),
                     "content_type": (last[2].get("content-type") or "").split(";")[0]})
        if n % 50 == 0:
            log(f"  {n}/{len(seen)}")
        time.sleep(gap)
    with open(data_dir / "gsc-pages-outside-sitemap.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    counts = defaultdict(int)
    for r in rows:
        counts[(r["kind"], r["final_status"])] += 1
    log(f"addresses outside the sitemap: {len(rows)}")
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        log(f"  {v:5d}  {k[0]} -> final {k[1]}")
    return rows
