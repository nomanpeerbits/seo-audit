"""Rows for the client workbook, all from the database and the saved check files in data/ (no network).

Every sheet is built from data already verified by the other commands (crawl, Search Console pulls, verify-hosts,
links, cannibal, dates). workbook.py writes them; this module only decides what each row says, in plain English.
"""
import csv
import re
from collections import defaultdict
from datetime import date

from .live import when
from .site import (ALT_SITE, ARTICLE_PREFIXES, HUB_PATHS, NEW_SINCE as _NEW, PAGE_TYPES, PERIODS, SITE, SKIP_WRONG_TITLE,
                   THIN_WORDS, excluded, fmt_day, span)

BARE = ALT_SITE          # the other host (www or not), whose copies count toward the main page
WINDOWS = [(p, span(p) + (" (peak)" if p == "peak" else "")) for p in ("peak", "before", "after") if p in PERIODS]
ARTICLE = ARTICLE_PREFIXES
HUBS = tuple(HUB_PATHS) + ("/sitemap/",)
NEW_SINCE = _NEW.isoformat()      # published on or after this: too early to judge from search data
FELL_POSITIONS = 10               # position this much worse after the drop = "lost ranking"
FELL_MIN_IMPR = 100               # ... when the page had at least this many views before
NEAR_COPY = 0.30                  # own text (template removed) this much the same = near-copy, rewrite one
TEMPLATE = 0.15                   # non-article pages this much the same = shared template sections
def periods_label(periods=PERIODS):
    """'4 periods' / '3 periods' / '1 period': the periods that were pulled per page, as set in the settings."""
    n = len([p for p in periods if p != "queries"])
    return f"{n} period" + ("" if n == 1 else "s")


PERIODS_LABEL = periods_label()    # shown in the "Other addresses" column names
# A page type with one of these words (any case) is short on purpose: legal pages, category and tag lists, author pages.
THIN_EXEMPT_WORDS = re.compile(r"\b(legal|privacy|terms|categor(?:y|ies)|tags?|authors?|contact)\b", re.I)
MAIN_SEARCH = f"Main search ({span('queries')})"
BEFORE_SHOWN = f"Times shown {span('before')}"


def _csv(path):
    return list(csv.DictReader(open(path, encoding="utf-8-sig"))) if path.exists() else []


def reviewed_index(rows):
    """Reviewed pairs keyed by the short path of both pages, so a file written with full addresses and one written
    with paths find the same pair as the pairs file."""
    return {(short(r["keep_page"]), short(r["other_page"])): r for r in rows}


def full(path_or_url):
    return path_or_url if path_or_url.startswith("http") else SITE + path_or_url


def short(url):
    return url.replace(SITE, "").replace(BARE, "") or "/"


def section(url):
    """The page type shown in the workbook, from [pages] page_types in the settings."""
    p = short(url)
    if p in HUBS:
        return "Home page" if p == "/" else "Section or list page"
    for pre, name in PAGE_TYPES:
        if p.startswith(pre):
            return name
    return "Product or site page"


def is_article(url):
    p = short(url)
    return p not in HUBS and p.startswith(ARTICLE)


def _fmt(n):
    return f"{n:,}" if isinstance(n, int) else n


# ---------------------------------------------------------------- data loading

class Data:
    """Everything the sheets need, loaded once."""

    def __init__(self, conn, data_dir):
        self.conn, self.d = conn, data_dir
        q = conn.execute
        self.pages = {r[0]: dict(zip(["url", "title", "title_len", "h1", "h1_count", "meta", "meta_len", "words",
                                      "author", "issues", "img_alt", "lang"], r)) for r in q(
            "SELECT url, title, title_length, h1, h1_count, meta_description, meta_description_length, word_count, "
            "author_name, issues, images_missing_alt, html_lang FROM pages")}
        self.dates = {r["url"]: r for r in _csv(data_dir / "page-dates.csv")}
        self.date_issues = defaultdict(list)
        for r in _csv(data_dir / "date-issues.csv"):
            self.date_issues[full(r["url"])].append(r)
        self.metrics = self._metrics()
        self.queries = self._queries()
        self.index = {u: (s, c) for u, s, c in q("SELECT url, status, last_crawled FROM gsc_index_status")}
        self.report_date = next(iter(q("SELECT MAX(report_date) FROM gsc_index_status").fetchone()), None) \
            if "report_date" in [c[1] for c in q("PRAGMA table_info(gsc_index_status)")] else None
        # A live URL Inspection from build day wins over the Page indexing report (a snapshot that lags by days).
        from .live import inspected, is_indexed
        self.live = inspected(conn)
        self.index_source = {u: "report" for u in self.index}
        for u, r in self.live.items():
            st = "Indexed" if is_indexed(r["verdict"]) else (r["coverage"] or "").replace("Page is not indexed: ", "") or r["verdict"]
            self.index[u] = (st, r["last_crawl_date"] or (self.index.get(u) or ("", ""))[1])
            self.index_source[u] = "live"
        self.winq = defaultdict(lambda: defaultdict(list))   # searches per page before / after the drop
        for u, per, qy, i, c, pos in q("SELECT url, period, query, impressions, clicks, position FROM gsc_queries "
                                       "WHERE period IN ('before', 'after')"):
            self.winq[u][per].append((i or 0, qy, c or 0, pos))
        for v in self.winq.values():
            for lst in v.values():
                lst.sort(reverse=True)
        try:
            self.wintot = {(u, per): (c, i, pos, ex) for u, per, c, i, pos, ex in q(
                "SELECT url, period, clicks, impressions, position, exact FROM gsc_page_window")}
        except Exception:
            self.wintot = {}
        self.inlinks = defaultdict(list)
        for src, tgt, anchor, in_main in q("SELECT source, target, anchor, in_main FROM page_links"):
            self.inlinks[tgt.split("#")[0]].append((src, anchor, in_main))
        self.h2 = defaultdict(list)
        for u, t in q("SELECT url, text FROM page_headings WHERE level = 2 ORDER BY url, position"):
            self.h2[u].append(t or "")
        self.pairs = _csv(data_dir / "cannibalisation-pairs.csv")
        self.reviewed = reviewed_index(_csv(data_dir / "cannibalisation-reviewed.csv"))
        self.wrong_titles = [r for r in _csv(data_dir / "wrong-titles.csv") if r["page"] not in SKIP_WRONG_TITLE]
        # addresses matching [pages] exclude_patterns in the settings are left out of the workbook
        self.hosts = [r for r in _csv(data_dir / "verify-hosts.csv") if not excluded(r.get("url"))]
        self.outside = [r for r in _csv(data_dir / "gsc-pages-outside-sitemap.csv") if not excluded(r["url"])]
        try:
            self.genai = {(u, p): (c, i) for u, p, c, i in q("SELECT url, period, clicks, impressions FROM gsc_genai_pages")}
        except Exception:             # the AI answers report has no API; loaded only when a file was saved by hand
            self.genai = {}
        self.links = q("""SELECT l.source, l.target, l.anchor, l.in_main, t.first_status, t.final_status, t.final_url
                          FROM page_links l JOIN link_targets t USING (target)
                          WHERE t.first_status IS NULL OR t.first_status <> 200""").fetchall()
        self.dups, self.own_share = self._dups()
        day = q("SELECT MAX(fetched_at) FROM pages").fetchone()[0]
        self.crawl_day = fmt_day(date.fromisoformat(day[:10])) if day else ""   # the day the crawl ran

    def _metrics(self):
        """Per page URL and window: clicks, impressions, position (impression-weighted). Jump links to a section of the
        page (#heading, which Google shows as extra links under a result) and copies on the other host are added in."""
        acc = defaultdict(lambda: [0, 0, 0.0])
        for u, p, c, i, pos in self.conn.execute(
                "SELECT url, period, clicks, impressions, position FROM gsc_page_metrics"):
            u = u.split("#")[0]
            key = (u.replace(BARE, SITE) if u.startswith(BARE) else u, p)
            a = acc[key]
            a[0] += c or 0
            a[1] += i or 0
            a[2] += (pos or 0) * (i or 0)
        return {k: (c, i, round(w / i, 1) if i else None) for k, (c, i, w) in acc.items()}

    def _queries(self):
        out = defaultdict(list)
        for u, qy, i, c, p in self.conn.execute(
                "SELECT url, query, impressions, clicks, position FROM gsc_queries WHERE period='queries'"):
            out[u].append((i or 0, qy, c or 0, p))
        for v in out.values():
            v.sort(reverse=True)
        return out

    def _dups(self):
        from . import overlap
        texts = {u: t for u, t in self.conn.execute("SELECT url, text FROM page_text WHERE text IS NOT NULL")}
        old = overlap.NEAR_DUP
        overlap.NEAR_DUP = 0.06
        try:
            pairs, own = overlap.duplicate_pairs(texts)
        finally:
            overlap.NEAR_DUP = old
        skip = ("/category/", "/author/", "/tag/")       # list pages repeat the articles' excerpts by design
        pairs = [p for p in pairs if short(p["page_a"]) not in HUBS and short(p["page_b"]) not in HUBS]
        pairs = [p for p in pairs if not any(s in p["page_a"] + p["page_b"] for s in skip)]
        return pairs, own


# ---------------------------------------------------------------- per-page facts

def page_facts(D):
    """Per sitemap page: the decisions that drive its recommendation, from the verified files."""
    f = defaultdict(lambda: defaultdict(list))
    for r in D.wrong_titles:
        f[full(r["page"])]["wrong_title"].append(r["title_belongs_to"])
    for r in D.reviewed.values():
        keep, other = full(r["keep_page"]), full(r["other_page"])
        if r["reviewed_action"].startswith("MERGE"):
            f[other]["merge_into"].append(r["keep_page"])
            f[keep]["receives"].append(r["other_page"])
        else:
            f[keep]["refocus"].append((r["other_page"], r["why (read: titles, H1, H2 outline, shared searches)"]))
            f[other]["refocus"].append((r["keep_page"], r["why (read: titles, H1, H2 outline, shared searches)"]))
    for p in D.pairs:
        if p["suggestion"] == "WATCH":
            continue
        for a, b in ((p["stronger_page"], p["weaker_page"]), (p["weaker_page"], p["stronger_page"])):
            f[full(a)]["competes"].append(f"{b} ({p['shared_searches']} searches)")
    for p in D.dups:
        key = ("near_copy" if p["similarity"] >= NEAR_COPY else
               "reused_text" if p["similarity"] >= (0.10 if is_article(p["page_a"]) or is_article(p["page_b"]) else TEMPLATE) else None)
        if key:
            for a, b in ((p["page_a"], p["page_b"]), (p["page_b"], p["page_a"])):
                f[a][key].append(f"{short(b)} ({p['similarity']:.0%} same)")
    return f


def _m(D, url, period):
    return D.metrics.get((url, period), (None, None, None))


def small_issues(D, url):
    p, out = D.pages[url], []
    if p["title_len"] and p["title_len"] > 60:
        out.append(f"Title is {p['title_len']} characters (Google cuts it after about 60)")
    if not p["meta"]:
        out.append("No meta description")
    elif p["meta_len"] and p["meta_len"] > 160:
        out.append(f"Meta description is {p['meta_len']} characters (over 160)")
    if p["h1_count"] == 0:
        out.append("No H1 (main heading)")
    elif p["h1_count"] and p["h1_count"] > 1:
        out.append(f"{p['h1_count']} H1 headings (should be one)")
    if p["img_alt"]:
        out.append(f"{p['img_alt']} images without alt text")
    if not p["lang"]:
        out.append("No language set on the page (html lang)")
    if (p["words"] is not None and p["words"] < THIN_WORDS and short(url) not in HUBS
            and not THIN_EXEMPT_WORDS.search(section(url)) and not excluded(url)):
        out.append(f"Thin page: only {p['words']} words of text")
    plain = {"not_updated_12m": "Not updated for over a year", "not_updated_6m": "Not updated for over 6 months",
             "old_year_in_title": "Title still shows last year", "shown_date_mismatch": "Date shown on the page differs from the real updated date",
             "update_not_seen_by_google": "Updated after Google's last visit (Google has not seen the update)",
             "not_crawled_60d": "Google has not visited for over 60 days", "no_updated_date": "No updated date",
             "no_published_date": "No published date", "sitemap_date_mismatch": "Sitemap date differs from the page's updated date"}
    for r in D.date_issues.get(url, []):
        if r["issue"] in plain:
            out.append(plain[r["issue"]])
    return out


NOT_ON_GOOGLE_VERDICTS = ("URL is not on Google", "URL is unknown to Google")
# Page indexing report statuses (and live coverage texts) that mean "not in Google", matched on key words.
_NOT_INDEXED_KINDS = re.compile(
    r"noindex|robots\.txt|soft 404|not found|\b40[134]\b|\b5xx\b|server error|redirect|duplicate|alternate|"
    r"crawled - currently|discovered - currently|unknown to google|blocked|not indexed", re.I)
_WHY = [("noindex", "The page tells Google not to index it (a noindex tag or header), so it cannot rank."),
        ("robots.txt", "robots.txt blocks Google from fetching this page, so it cannot rank."),
        ("blocked", "The server refused Google's request for this page, so it cannot rank."),
        ("soft 404", "Google treats this page as a 'soft 404' (it looks empty or like an error page), so it cannot rank."),
        ("not found", "This address answers 404 (not found) to Google, so it cannot rank."),
        ("404", "This address answers 404 (not found) to Google, so it cannot rank."),
        ("server error", "The server returned an error when Google asked for this page, so it cannot rank."),
        ("redirect", "Google sees this address as a redirect to another page."),
        ("alternate page", "Google treats this page as an alternate of another page (it points its canonical there)."),
        ("duplicate", "Google treats this page as a copy of another page and shows that one instead."),
        ("crawled - currently", "Google crawled this page and chose not to index it, so it cannot rank."),
        ("discovered - currently", "Google knows this page but has not crawled it yet, so it cannot rank."),
        ("unknown to google", "Google has never seen this page (no crawl, no link it followed), so it cannot rank.")]


def _report_says_not_indexed(status):
    return bool(status) and not status.lower().startswith(("indexed", "submitted and indexed", "url is on google")) \
        and bool(_NOT_INDEXED_KINDS.search(status))


def _not_in_google_why(coverage):
    c = (coverage or "").replace("–", "-").lower()
    return next((why for key, why in _WHY if key in c), f"Google says: {coverage}, so it cannot rank." if coverage else
                "Google does not have this page in its index, so it cannot rank.")


def recommend(D, url, facts):
    """(recommendation, why, priority) for one page, first matching rule wins."""
    f = facts.get(url, {})
    status = (D.index.get(url) or ("", ""))[0]
    pub = (D.dates.get(url) or {}).get("published", "") or ""
    pre, post, peak = _m(D, url, "before"), _m(D, url, "after"), _m(D, url, "peak")
    if f.get("wrong_title"):
        return "Fix now", f"The title Google shows belongs to another page ({f['wrong_title'][0]}). Change the SEO title.", "High"
    if f.get("merge_into"):
        return "Merge into another page", (f"Covers the same topic as {f['merge_into'][0]}, and Google splits the same searches "
                                           f"between them. Move any unique section there, then 301 this page to it."), "High"
    status = status.replace("–", "-")
    live = D.live.get(url)
    if live is not None:      # a live URL Inspection decides, whatever the coverage text says (noindex, 404, redirect, ...)
        uc, gc = (live.get("user_canonical") or "").strip(), (live.get("google_canonical") or "").strip()
        if live["verdict"] in NOT_ON_GOOGLE_VERDICTS and uc.startswith("http") and uc == gc and uc != url:
            # Out of Google on purpose: its canonical points to another page and Google agrees. Not a fault.
            return ("Remove from sitemap: points to another page",
                    f"Its canonical points to {short(uc)} and Google agrees, so Google shows that page instead (live URL "
                    "Inspection, build day). That is fine if intended; take this address out of the sitemap and link to "
                    f"{short(uc)} instead.", "Low")
        if live["verdict"] in NOT_ON_GOOGLE_VERDICTS:
            return ("Fix now: not in Google", _not_in_google_why(live["coverage"] or live["verdict"]) +
                    " (live URL Inspection, build day). See the Fix checklist for the steps.", "High")
    elif _report_says_not_indexed(status):
        return ("Check: Google's report says not indexed", f"Google's Page indexing report (as of {D.report_date}) "
                f"says: {status}. Not yet confirmed with a live URL Inspection.", "Medium")   # the report is a snapshot
    if f.get("receives"):
        return "Keep: another page merges into it", (f"Keep this page. Merge {', '.join(f['receives'])} into it "
                                                     f"(move their unique sections here) and 301 them to this page."), "High"
    if f.get("decision"):
        return "Decision needed", f["decision"][0] + ".", "Medium"
    if f.get("refocus"):
        o, why = f["refocus"][0]
        return "Keep and refocus", f"Competes with {o} for the same searches. {why}.", "Medium"
    if any(s.startswith("Thin page") for s in small_issues(D, url)):
        return "Rewrite: thin page", (f"Only {D.pages[url]['words']} words of text. Google rarely ranks a page this short for a "
                                      "real search. Expand it into a full page, or merge it into a fuller page and 301 it."), "Medium"
    if f.get("near_copy"):
        return "Rewrite: near-copy", f"Most of its own text is the same as {f['near_copy'][0]}. Write content specific to this page.", "Medium"
    if pub >= NEW_SINCE:
        return "New page: too early to judge", f"Published {pub[:10]}. Google needs a few months before its numbers mean much.", "Low"
    if pre[1] and pre[1] >= FELL_MIN_IMPR and post[2] and pre[2] and post[2] - pre[2] >= FELL_POSITIONS:
        return "Improve: lost ranking after the drop", (f"Average position fell from {pre[2]} to {post[2]} after the drop "
                                                       f"({_fmt(pre[1])} views before). Update facts, examples and dates; "
                                                       f"make it the best answer for its main search."), "Medium"
    if any("over a year" in s for s in small_issues(D, url)) or any(r["issue"] == "old_year_in_title" for r in D.date_issues.get(url, [])):
        return "Refresh content", "Not updated for over a year, or the title shows last year. Update it and its date.", "Medium"
    if is_article(url) and not any(x[1] for x in (pre, post, peak)):
        return "Review: barely shown in Google", ("Google showed it for no search in any period we checked, so it gets very few "
                                                  "views. Improve it, merge it into a stronger page on the same topic, or leave it."), "Low"
    if small_issues(D, url):
        return "Keep, small fixes", "Page is fine; fix the small items in the 'Issues on this page' column.", "Low"
    return "Keep as is", "No problems found.", ""


# ---------------------------------------------------------------- sheets

def all_pages(D):
    facts = page_facts(D)
    rows = []
    for url in sorted(D.pages):
        p, dt = D.pages[url], D.dates.get(url, {})
        rec, why, prio = recommend(D, url, facts)
        f = facts.get(url, {})
        status, crawled = D.index.get(url) or ("", "")
        top = (D.queries.get(url) or [(None, "", 0, None)])[0]
        row = {"Our recommendation": rec, "Why": why, "Priority": prio, "URL": url, "Page type": section(url),
               "Topic group": dt.get("cluster", "")}
        for per, label in WINDOWS:
            c, i, pos = _m(D, url, per)
            row[f"Clicks {label}"], row[f"Times shown {label}"], row[f"Position {label}"] = c, i, pos
        pre, post = _m(D, url, "before")[2], _m(D, url, "after")[2]
        row["Position change after the drop (+ = worse)"] = round(post - pre, 1) if pre and post else None
        row.update({
            MAIN_SEARCH: top[1], "Main search: times shown": top[0], "Main search: position": round(top[3], 1) if top[3] is not None else None,
            "Searches it showed for": len(D.queries.get(url, [])),
            "Competes with (same searches)": "; ".join(f.get("competes", [])[:5]),
            "Text same as": "; ".join((f.get("near_copy", []) + f.get("reused_text", []))[:3]),
            "Text unique to this page": f"{D.own_share[url]:.0%}" if url in D.own_share else "",
            f"In Google AI answers ({span('after', False)}, times shown)": (D.genai.get((url, "after")) or (None, None))[1],
            "Google index status": status, "Google last crawled": (crawled or "")[:10],
            "Index status checked": (f"Live URL Inspection, {when(D.live[url])}" if url in D.live else
                                     f"Google's Page indexing report (as of {D.report_date})" if status else ""),
            "Published": (dt.get("published") or "")[:10], "Updated": (dt.get("updated") or "")[:10],
            "Date shown on page": dt.get("shown_on_page", ""), "Author": p["author"] or "",
            "Words": p["words"], "Title": p["title"], "Title length": p["title_len"], "H1": p["h1"],
            "Meta description": p["meta"], "Meta length": p["meta_len"],
            "Issues on this page": "\n".join(small_issues(D, url)),
            "Status": "", "Owner": "", "Notes": ""})
        rows.append(row)
    order = {"High": 0, "Medium": 1, "Low": 2, "": 3}
    rows.sort(key=lambda r: (order[r["Priority"]], r["Our recommendation"], -(r.get(BEFORE_SHOWN) or 0)))
    return rows


def redirects(D):
    rows = []
    for r in D.reviewed.values():
        if r["reviewed_action"].startswith("MERGE"):
            rows.append({"Old address (redirect from)": full(r["other_page"]), "New address (redirect to)": full(r["keep_page"]),
                         "Type": "301 (permanent)", "Why": "Merged: both pages covered the same topic (see Fix checklist).",
                         "When": "After the content is moved across", "Status": "", "Notes": ""})
    for r in _csv(D.d / "dead-redirects.csv"):       # chosen by hand: dead address -> closest live page (checked 200)
        rows.append({"Old address (redirect from)": full(r["from"]), "New address (redirect to)": full(r["to"]),
                     "Type": "301 (permanent)", "Why": r["why"], "When": "Now", "Status": "", "Notes": ""})
    return rows


def competing(D):
    rows = []
    for p in D.pairs:
        k = (short(p["stronger_page"]), short(p["weaker_page"]))
        rv = D.reviewed.get(k) or D.reviewed.get((k[1], k[0]))
        kind = ("Merge" if rv and rv["reviewed_action"].startswith("MERGE") else
                "Keep both, refocus" if rv or p["suggestion"] == "DIFFERENTIATE" else "Small overlap")
        a, b = p["stronger_page"], p["weaker_page"]
        if rv and short(rv["keep_page"]) == short(b):
            a, b = b, a
        pos_a, pos_b = ((p["stronger_avg_pos_on_shared"], p["weaker_avg_pos_on_shared"]) if a == p["stronger_page"]
                        else (p["weaker_avg_pos_on_shared"], p["stronger_avg_pos_on_shared"]))
        found = (f"Google shows both pages for {p['shared_searches']} searches ({_fmt(int(p['shared_search_impressions']))} views). "
                 f"{float(p['weaker_share_shared']):.0%} of {p['weaker_page']}'s views come from these shared searches. "
                 f"Average position on them: page A {pos_a}, page B {pos_b}.")
        todo = {"Merge": f"1. Move any section only page B has into page A.\n2. 301 page B to page A.\n3. Point internal links at page A.",
                "Keep both, refocus": ("1. Give each page its own main search (page A keeps the shared one).\n"
                                       "2. Change page B's title and H1 so they no longer target it.\n"
                                       "3. Link page B to page A, using the shared search as the link text."),
                "Small overlap": "No action now. Re-check after the bigger fixes."}[kind]
        rows.append({"Type": kind, "What we found": found, "What to do": todo,
                     "Our note (pages read by hand)": (rv or {}).get("why (read: titles, H1, H2 outline, shared searches)", ""),
                     "Page A (keep / main)": full(a), "Page B": full(b), "Shared searches": int(p["shared_searches"]),
                     "Views on shared searches": int(p["shared_search_impressions"]),
                     "Share of the weaker page's views on shared searches": f"{float(p['weaker_share_shared']):.0%}",
                     "Text the same": f"{float(p['text_similarity']):.0%}" if p["text_similarity"] else "0%",
                     "Read by hand": "Yes" if rv else "No",
                     "Stronger page (Google data)": full(p["stronger_page"]),
                     "Examples (search: views, position of stronger page vs weaker page)": p["top_shared_searches"]})
    order = {"Merge": 0, "Keep both, refocus": 1, "Small overlap": 2}
    rows.sort(key=lambda r: (order[r["Type"]], r["Read by hand"] != "Yes", -r["Views on shared searches"]))
    return rows


def competing_searches(D):
    from .overlap import cannibal_queries
    from .site import is_branded
    rows = [dict(url=u, query=qy, impressions=i, clicks=c, position=p) for u, v in D.queries.items() for i, qy, c, p in v]
    out = []
    for c in cannibal_queries([r for r in rows if not is_branded(r["query"])]):
        out.append({"Search": c["query"], "Times shown (all our pages)": c["total_impressions"], "Pages competing": len(c["pages"]),
                    "Pages (times shown, position)": "\n".join(f"{short(r['url'])} ({_fmt(r['impressions'])}, pos {round(r['position'] or 0, 1)})"
                                                               for r in c["pages"]),
                    "What it means": "Google splits this search between our pages, so none ranks as well as one strong page would."})
    return out


def duplicates(D):
    rows = []
    for p in D.dups:
        a, b, s = p["page_a"], p["page_b"], p["similarity"]
        blog = is_article(a) and is_article(b)
        if s >= NEAR_COPY:
            kind, todo = ("Near-copy pages",
                          "1. Decide whether both pages need to exist.\n2. If yes, write content specific to each "
                          "(its own examples, features, use cases).\n3. If they are versions for different countries, mark them "
                          "with hreflang tags, or noindex one.")
        elif not blog and s >= TEMPLATE:
            kind, todo = ("Shared template sections",
                          "Normal for pages built on one template, but each page should carry more of its own content. "
                          "When the page is next updated, add sections specific to it (its own use cases, examples, FAQs).")
        elif not blog:
            kind, todo = ("Small overlap (template)", "No action.")
        elif blog and s < 0.10:
            kind, todo = ("Some shared text (6–9%)",
                          "Low priority. When either page is next updated, rewrite the shared paragraphs for its own reader.")
        elif blog:
            kind, todo = ("Reused text between articles",
                          "1. Find the repeated paragraphs (often the same intro, comparison or list text reused across articles).\n"
                          "2. Rewrite them for each article's reader.")
        else:
            kind, todo = ("Reused text between articles", "Rewrite the shared paragraphs for each article's reader.")
        rows.append({"Type": kind, "What we found": f"{s:.0%} of the two pages' own text is the same (menus and footer left out).",
                     "What to do": todo, "Page A": a, "Page B": b, "Text the same": f"{s:.0%}",
                     "Own text only on page A": f"{D.own_share.get(a, 0):.0%}", "Own text only on page B": f"{D.own_share.get(b, 0):.0%}"})
    order = ["Near-copy pages", "Reused text between articles", "Shared template sections", "Some shared text (6–9%)",
             "Small overlap (template)"]
    rows.sort(key=lambda r: (order.index(r["Type"]), -float(r["Text the same"].rstrip("%"))))
    return rows


def internal_links(D):
    rows = []
    fix = {full(r["from"]): full(r["to"]) for r in _csv(D.d / "dead-redirects.csv")}
    for src, tgt, anchor, in_main, fs, final, furl in D.links:
        if "/cdn-cgi/l/email-protection" in tgt:
            continue
        broken = fs == 404 or final == 404
        rows.append({"Problem": "Broken link (page not found)" if broken else "Link to an address that forwards",
                     "On this page": src, "Link text": anchor, "Link points to": tgt,
                     "Change the link to": fix.get(tgt, furl),
                     "Where on the page": "In the article text" if in_main else "Outside the article (menu, button, sidebar or footer)",
                     "Why": "Visitors and Google hit a dead page." if broken else
                            "Each forward is an extra step for Google and visitors; link straight to the final address.",
                     "Status": "", "Notes": ""})
    rows.sort(key=lambda r: (r["Problem"] != "Broken link (page not found)", r["Link points to"], r["On this page"]))
    return rows


def address_checks(D):
    plain = {"OK: one permanent": "Fine: one permanent redirect to the main address",
             "REDIRECT CHAIN": "Two jumps before the right page (fix with one redirect rule)",
             "asset served on": "Image or file loads on the other host without forwarding (fix with one redirect rule)",
             "does not resolve": "Address does not exist any more (no action)",
             "OK: live main-host page": "Fine: live page on the main address", "ends in 404": "Ends on 'page not found'",
             "DUPLICATE": "Loads on another host without forwarding", "TEMPORARY": "Temporary redirect (302); should be permanent (301)"}
    rows = []
    for r in D.hosts:
        v = r["verdict"]
        label = next((t for k, t in plain.items() if v.startswith(k)), v)
        host = r["url"].split("/")[2]
        if host not in (SITE.split("/")[2], BARE.split("/")[2]) and (v.startswith(("DUPLICATE", "other")) or label == v):
            label = "Separate subdomain (customer app, help centre or staging): its own site, no action here"
        rows.append({"What happens today": label, "Address checked": r["url"], "Why we checked it": r["why_checked"],
                     "Kind": "Image or file" if r["kind"] == "asset" else "Page",
                     "First answer": r["browser_first_status"], "Forwards to": r["browser_location"],
                     "Jumps": r["browser_hops"], "Final answer": r["browser_final_status"], "Final address": r["browser_final_url"],
                     "Redirect done by": r["browser_redirect_by"] or ""})
    order = ["Two jumps", "Image or file", "Loads on another", "Temporary", "Ends on", "Address does", "Separate", "Fine"]
    rows.sort(key=lambda r: next((i for i, k in enumerate(order) if r["What happens today"].startswith(k)), 9))
    return rows


def other_urls(D):
    """Every address Google knows that is not in the sitemap (outside.py), with what it does today and what to do."""
    rows = []
    dead = {full(r["from"]): full(r["to"]) for r in _csv(D.d / "dead-redirects.csv")}
    for r in D.outside:
        fs, final, kind = r["first_status"], r["final_status"], r["kind"]
        idx = r["google_index_status"]
        if kind in (".md copy", ".txt copy"):
            what = f"Plain-text copy of a page (.md / .txt); answers {final}" + ("" if r["x_robots_tag"] else ", no noindex header")
            todo = ("If these copies should not show in Google, send an X-Robots-Tag: noindex header for them; otherwise no "
                    "action. (Leave them out of the workbook with [pages] exclude_patterns.)")
        elif kind == "site file":
            what, todo = f"Framework or CDN file; answers {final}", "No action (Google drops these by itself)."
        elif final == "404" or final == 404:
            what = "Shows 'page not found'"
            todo = (f"Add a 301 to {dead[r['url']]} (Redirects tab)." if r["url"] in dead else
                    "No action: no clicks and few views; Google drops it by itself.")
        elif fs in ("301", "308") and final == "200":
            what, todo = f"Forwards correctly to {r['final_url']}", "No action. Google will drop the old address over time."
        elif fs in ("302", "307"):
            what, todo = f"Temporary redirect ({fs}) to {r['final_url']}", "Make it a 301 (see Fix checklist, clean-ups)."
        elif final == "200" and kind == "page with ?parameters":
            what = "Same page with a ?parameter added" + (f"; canonical points to {r['final_canonical']}" if r["final_canonical"] else "")
            todo = "No action: the canonical tag points Google to the clean address."
        elif final == "200" and kind == "other host":
            what, todo = f"Page on another subdomain ({r['url'].split('/')[2]}); answers 200", "See Fix checklist, clean-ups."
        elif final == "200":
            what, todo = "Live page that is not in the sitemap", "Add it to the sitemap if it should rank; otherwise noindex it."
        else:
            what, todo = f"First answer {fs}, final {final}", "Check."
        rows.append({"What happens today": what, "What to do": todo, "Kind": kind, "Address Google showed": r["url"],
                     "Google index status": idx, f"Clicks ({PERIODS_LABEL})": int(r["clicks_5windows"] or 0),
                     f"Times shown ({PERIODS_LABEL})": int(r["impressions_5windows"] or 0),
                     "Periods it appeared": ", ".join(span(w) or w for w in r["windows"].split(",") if w),
                     "First answer": fs, "Final answer": final, "Final address": r["final_url"],
                     "Canonical on final page": r["final_canonical"], "X-Robots-Tag header": r["x_robots_tag"]})
    order = ["Shows", "Temporary", "Live page", "Page on", "Plain-text copy", "Same page", "Forwards", "Framework"]
    rows.sort(key=lambda r: (next((i for i, k in enumerate(order) if r["What happens today"].startswith(k)), 9),
                             -r[f"Times shown ({PERIODS_LABEL})"]))
    return rows
