"""Check, on the live site, what Google reported: before we tell anyone to fix something, we see it ourselves.

    python3 -m seo_audit verify-hosts      # -> data/verify-hosts.csv
    python3 -m seo_audit verify-wayback    # -> data/verify-wayback.csv

verify-hosts takes every URL Google said it crawled on another host or as a duplicate (Crawl stats examples,
Page indexing groups) plus every sitemap URL in its other-host (www or not) / http form, and asks the live site, WITHOUT following
redirects, as a normal browser (NOT as Googlebot: Cloudflare answers 403 to a Googlebot user agent that does not
come from Google's own servers, so only Search Console's URL Inspection can show what real Googlebot gets):
  status, Location header, every hop to the final URL, final status, canonical tag and robots tag of the final page,
  cache headers (Cloudflare / LiteSpeed), so we can say exactly what a visitor and Google get today.

verify-wayback asks the Internet Archive what it saw on the other host (www or not) and on [site] other_hosts
(e.g. staging) in the weeks before the drop, and reads the canonical tag of a few archived copies: the history Search
Console cannot show us.
"""
import csv
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .site import ALT_HOST, DROP_DATE, HOST, MAIN_HOST, OTHER_HOSTS, SITE

UA = {"browser": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
                 "Chrome/131.0 Safari/537.36",
      "googlebot": "Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/131.0 Mobile Safari/537.36 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"}
CANON = re.compile(r'<link[^>]+rel=["\']canonical["\'][^>]*>', re.I)
HREF = re.compile(r'href=["\']([^"\']+)["\']', re.I)
ROBOTS = re.compile(r'<meta[^>]+name=["\']robots["\'][^>]*content=["\']([^"\']+)["\']', re.I)
ASSET = re.compile(r"/wp-content/|/wp-includes/|\.(svg|png|webp|jpe?g|gif|css|js|ico|woff2?|pdf|xml|txt)(\?|$)", re.I)
KEEP_HEADERS = ("location", "cf-cache-status", "x-litespeed-cache", "x-litespeed-tag", "x-robots-tag", "server",
                "x-redirect-by", "cache-control", "age")


HOST_FIELDS = ["url", "why_checked", "kind", "browser_first_status", "browser_location", "browser_hops",
               "browser_final_status", "browser_final_url", "browser_canonical", "browser_robots", "browser_redirect_by",
               "browser_cache", "browser_error", "verdict"]


def _on_site(url):
    """True for the site's own domain or one of its subdomains (not for notexample.com)."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host == HOST or host.endswith("." + HOST)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def one_hop(url, ua):
    req = urllib.request.Request(url, headers={"User-Agent": UA[ua], "Accept-Encoding": "identity"})
    try:
        r = _opener.open(req, timeout=30)
        return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(400_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, ""
    except Exception as e:  # DNS, TLS, timeout
        return None, {"error": str(e)[:120]}, ""


def trace(url, ua, max_hops=6):
    """Follow redirects by hand so every hop is recorded."""
    hops, cur = [], url
    for _ in range(max_hops):
        status, h, body = one_hop(cur, ua)
        hops.append((status, cur, h))
        loc = h.get("location")
        if status in (301, 302, 303, 307, 308) and loc:
            cur = urllib.parse.urljoin(cur, loc)
            continue
        canon = next((HREF.search(t).group(1) for t in CANON.findall(body) if HREF.search(t)), "")
        robots = (ROBOTS.search(body) or [None, ""])[1] if body else ""
        return hops, canon, robots
    return hops, "", ""


def variants(path):
    """The other forms of a page address that must forward to the main one in one step."""
    return {"https-alt-host": f"https://{ALT_HOST}{path}", "http-alt-host": f"http://{ALT_HOST}{path}",
            "http-main-host": f"http://{MAIN_HOST}{path}"}


def candidate_urls(conn, data_dir):
    """(url, why) pairs: what Google reported, plus the other-host and http forms of every sitemap page."""
    out = {}
    cs = max(sorted((data_dir / "gsc").glob("crawl-stats-*.json")), default=data_dir / "gsc" / "none.json")
    if cs.exists():
        for u, day in json.load(open(cs)).get("other_host_200_examples", []):
            if u:
                out[u] = f"Crawl stats: Google got 200 on {day}"
    for status, url in conn.execute("SELECT status, url FROM gsc_index_status WHERE status <> 'Indexed'"):
        if _on_site(url):
            out.setdefault(url, f"Page indexing: {status}")
    for (url,) in conn.execute("SELECT url FROM pages"):
        path = url.replace(SITE, "")
        for kind, v in variants(path).items():
            out.setdefault(v, f"sitemap page, {kind} form")
    return out


def _check(url, why, gap):
    rec = {"url": url, "why_checked": why}
    rec["kind"] = "asset" if ASSET.search(url) else "page"
    for ua in ("browser",):
        hops, canon, robots = trace(url, ua)
        first, last = hops[0], hops[-1]
        rec.update({f"{ua}_first_status": first[0], f"{ua}_location": first[2].get("location", ""),
                    f"{ua}_hops": len(hops) - 1, f"{ua}_final_status": last[0], f"{ua}_final_url": last[1],
                    f"{ua}_canonical": canon, f"{ua}_robots": robots,
                    f"{ua}_redirect_by": first[2].get("x-redirect-by", ""),
                    f"{ua}_cache": " ".join(f"{k}={first[2][k]}" for k in ("cf-cache-status", "x-litespeed-cache")
                                            if k in first[2]),
                    f"{ua}_error": first[2].get("error", "")})
        time.sleep(gap)
    rec["verdict"] = verdict(rec)
    return rec


def verify_hosts(conn, data_dir, gap=0.4, log=print, limit=None, workers=4):
    """Checks run 4 at a time (each one is a few sequential requests), results kept in input order."""
    from concurrent.futures import ThreadPoolExecutor
    items = list(candidate_urls(conn, data_dir).items())[: limit or None]
    rows = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for n, rec in enumerate(ex.map(lambda it: _check(it[0], it[1], gap), items), 1):
            rows.append(rec)
            if n % 100 == 0 or n == len(items):
                log(f"  {n}/{len(items)}")
    path = data_dir / "verify-hosts.csv"
    if not rows:
        log("nothing to check: no pages or Google-reported addresses found (run the crawl first)")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else HOST_FIELDS)
        w.writeheader()
        w.writerows(rows)
    return rows, path


def verdict(r):
    www = SITE + "/"
    b = r["browser_first_status"]
    if b is None:
        return "does not resolve / no answer"
    final = r["browser_final_url"]
    if b == 200 and not final.startswith(www) and r["kind"] == "asset":
        return "asset served on a non-main host (no redirect)"
    if b == 200 and not final.startswith(www):
        return "DUPLICATE: serves 200 on a non-canonical host" + (
            " (canonical points to main host)" if r["browser_canonical"].startswith(www) else " (no main-host canonical)")
    if b in (301, 308) and r["browser_hops"] == 1 and final.startswith(www) and r["browser_final_status"] == 200:
        return "OK: one permanent redirect to a live main-host page"
    if b in (301, 308) and final.startswith(www) and r["browser_final_status"] == 200:
        return f"REDIRECT CHAIN: {r['browser_hops']} hops to a live main-host page"
    if b in (302, 307):
        return "TEMPORARY redirect (302/307), should be 301"
    if r["browser_final_status"] == 404:
        return "ends in 404"
    if b == 200:
        return "OK: live main-host page"
    return f"other: first {b}, final {r['browser_final_status']}"


def verify_wayback(data_dir, start=None, end=None, log=print):
    """What the Internet Archive captured on the other host and [site] other_hosts in the four weeks before the drop."""
    from datetime import timedelta
    start = start or (DROP_DATE - timedelta(days=28)).strftime("%Y%m%d")
    end = end or DROP_DATE.strftime("%Y%m%d")
    rows = []
    for host in (ALT_HOST, *OTHER_HOSTS):
        q = (f"https://web.archive.org/cdx/search/cdx?url={host}/*&from={start}&to={end}&output=json"
             f"&fl=timestamp,original,statuscode,mimetype&filter=mimetype:text/html&limit=2000")
        try:
            data = json.loads(urllib.request.urlopen(urllib.request.Request(q, headers={"User-Agent": UA["browser"]}),
                                                     timeout=60).read() or b"[]")
        except Exception as e:
            log(f"  {host}: archive lookup failed ({e})")
            continue
        for ts, orig, code, mime in data[1:]:
            host_of = urllib.parse.urlsplit(orig).hostname or ""
            if host_of != host:   # the www host is matched by the wildcard too
                continue
            rows.append({"host": host, "timestamp": ts, "url": orig, "status": code, "canonical": ""})
        time.sleep(2)
    for r in [r for r in rows if r["status"] == "200"][:15]:   # read the canonical of a sample of 200 copies
        snap = f"https://web.archive.org/web/{r['timestamp']}id_/{r['url']}"
        try:
            body = urllib.request.urlopen(urllib.request.Request(snap, headers={"User-Agent": UA["browser"]}),
                                          timeout=60).read(400_000).decode("utf-8", "replace")
            r["canonical"] = next((HREF.search(t).group(1) for t in CANON.findall(body) if HREF.search(t)), "(none)")
        except Exception as e:
            r["canonical"] = f"(could not read: {str(e)[:60]})"
        time.sleep(2)
    path = data_dir / "verify-wayback.csv"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["host", "timestamp", "url", "status", "canonical"])
        w.writeheader()
        w.writerows(rows)
    return rows, path
