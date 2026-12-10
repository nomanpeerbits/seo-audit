"""Pages that compete for the same Google searches (keyword cannibalisation), from Search Console data only.

    python3 -m seo_audit cannibal     # -> data/cannibalisation-pairs.csv, data/cannibalisation-queries.csv

Evidence is what Google did, not what words the pages share: a search counts when two or more of our pages each
got at least 15% of its impressions (overlap.cannibal_queries; brand searches left out). Pairs are then rolled up;
the page to keep is the one with clearly more clicks, else the one ranking better on the shared searches
(pick_keeper), and each pair gets a FIRST suggestion, which a person confirms by reading both pages before it goes in the report:

  MERGE (301 weaker -> stronger)  most of the weaker page's impressions come from searches the stronger page also
                                  gets, so it adds little on its own; both pages are articles.
  DIFFERENTIATE                   real overlap, but the weaker page also has its own searches, or one page is a
                                  product / landing page that must stay: change the title / H1 / focus and point
                                  internal links for the shared searches at the main page.
  WATCH                           small overlap.
"""
import csv
from collections import defaultdict

from .overlap import cannibal_queries, duplicate_pairs
from .site import ARTICLE_PREFIXES, BRAND_WORDS, SITE, is_branded

PERIOD = "queries"      # the long search window in the settings ([periods] queries)
MERGE_SHARE = 0.5     # weaker page: share of its impressions that come from the shared searches
DIFF_SHARE = 0.2
MIN_SHARED = 3        # fewer shared searches than this is one big search, not two pages on one topic
ARTICLE = tuple(p.strip("/").split("/")[0] for p in ARTICLE_PREFIXES)   # first folders that hold articles


def _section(url):
    p = url.replace(SITE, "").strip("/").split("/")
    return p[0] if p and p[0] else "home"


def pick_keeper(a, b, total, pos, click_gap=10):
    """Page to keep: clearly more clicks wins; otherwise the better average position on the shared searches;
    then more impressions overall. On small sites clicks are tiny, so a 4-vs-0 click gap means nothing."""
    if abs(total[a][0] - total[b][0]) >= click_gap:
        return tuple(sorted((a, b), key=lambda u: -total[u][0]))
    return tuple(sorted((a, b), key=lambda u: (pos[u] if pos[u] is not None else 999, -total[u][1])))


def suggest(stronger, weaker, weaker_share, n_shared=MIN_SHARED):
    if n_shared < MIN_SHARED:
        return "WATCH", f"only {n_shared} shared search(es)"
    articles = _section(stronger) in ARTICLE and _section(weaker) in ARTICLE
    if weaker_share >= MERGE_SHARE and articles:
        return "MERGE", f"{weaker_share:.0%} of the weaker page's impressions are on searches the stronger page also gets"
    if weaker_share >= DIFF_SHARE or (weaker_share >= MERGE_SHARE and not articles):
        why = "" if articles else "; not both articles, so keep both"
        return "DIFFERENTIATE", f"{weaker_share:.0%} of the weaker page's impressions are shared{why}"
    return "WATCH", f"only {weaker_share:.0%} of the weaker page's impressions are shared"


def run(conn, out_dir, period=PERIOD, log=print):
    rows = [dict(url=u, query=q, impressions=i or 0, clicks=c or 0, position=p) for u, q, i, c, p in conn.execute(
        "SELECT url, query, impressions, clicks, position FROM gsc_queries WHERE period=? AND country='all'",
        (period,))]
    pages_with_data = {r["url"] for r in rows}
    total = defaultdict(lambda: [0, 0])          # url -> [clicks, impressions] over all its searches
    for r in rows:
        total[r["url"]][0] += r["clicks"]
        total[r["url"]][1] += r["impressions"]
    conflicts = cannibal_queries([r for r in rows if not is_branded(r["query"])])

    pairs = defaultdict(lambda: {"q": [], "imp": defaultdict(int), "wpos": defaultdict(float)})
    for c in conflicts:
        ps = c["pages"]
        for i in range(len(ps)):
            for j in range(i + 1, len(ps)):
                a, b = sorted((ps[i], ps[j]), key=lambda r: r["url"])
                p = pairs[(a["url"], b["url"])]
                p["q"].append((c["query"], c["total_impressions"], a, b))
                p["imp"][a["url"]] += a["impressions"]
                p["imp"][b["url"]] += b["impressions"]
                for r in (a, b):
                    p["wpos"][r["url"]] += (r["position"] or 100) * r["impressions"]

    texts = {u: t for u, t in conn.execute("SELECT url, text FROM page_text WHERE text IS NOT NULL")}
    sim = {(d["page_a"], d["page_b"]): d["similarity"] for d in _all_similarity(texts, pairs)}
    meta = {u: (t, h) for u, t, h in conn.execute("SELECT url, title, h1 FROM pages")}

    out = []
    for (a, b), p in pairs.items():
        pos = {u: round(p["wpos"][u] / p["imp"][u], 1) if p["imp"][u] else None for u in (a, b)}
        strong, weak = pick_keeper(a, b, total, pos)
        share = p["imp"][weak] / total[weak][1] if total[weak][1] else 0
        action, why = suggest(strong, weak, share, len(p["q"]))
        p["q"].sort(key=lambda x: -x[1])
        ex = "; ".join(f"{q} ({n} impr, pos {_pos(x, y, strong)} vs {_pos(x, y, weak)})"
                       for q, n, x, y in p["q"][:6])
        out.append({
            "suggestion": action, "reason": why,
            "stronger_page": strong.replace(SITE, ""), "weaker_page": weak.replace(SITE, ""),
            "stronger_clicks": total[strong][0], "stronger_impressions": total[strong][1],
            "weaker_clicks": total[weak][0], "weaker_impressions": total[weak][1],
            "shared_searches": len(p["q"]), "shared_search_impressions": sum(n for _, n, _, _ in p["q"]),
            "weaker_share_shared": round(share, 2),
            "stronger_avg_pos_on_shared": pos[strong], "weaker_avg_pos_on_shared": pos[weak],
            "text_similarity": sim.get((a, b), 0.0),
            "stronger_title": (meta.get(strong) or ("", ""))[0], "weaker_title": (meta.get(weak) or ("", ""))[0],
            "top_shared_searches": ex})
    order = {"MERGE": 0, "DIFFERENTIATE": 1, "WATCH": 2}
    out.sort(key=lambda r: (order[r["suggestion"]], -r["shared_search_impressions"]))

    with open(out_dir / "cannibalisation-pairs.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]) if out else ["suggestion"])
        w.writeheader()
        w.writerows(out)
    with open(out_dir / "cannibalisation-queries.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["query", "total_impressions", "pages", "page_impressions_and_position"])
        for c in conflicts:
            w.writerow([c["query"], c["total_impressions"], len(c["pages"]), "; ".join(
                f"{r['url'].replace(SITE, '')} ({r['impressions']}, pos {r['position']})" for r in c["pages"])])
    counts = defaultdict(int)
    for r in out:
        counts[r["suggestion"]] += 1
    log(f"pages with search data: {len(pages_with_data)}, rows: {len(rows)}, competing searches: {len(conflicts)}, "
        f"page pairs: {len(out)} ({dict(counts)})")
    return out, conflicts


def _pos(a, b, url):
    r = a if a["url"] == url else b
    return round(r["position"], 1) if r and r.get("position") is not None else "?"


def _all_similarity(texts, pairs):
    """Shingle similarity (template text removed) for just the competing pairs, with no lower cut-off."""
    from . import overlap
    old = overlap.NEAR_DUP
    overlap.NEAR_DUP = 0.0
    try:
        wanted = {u for k in pairs for u in k}
        found, _ = duplicate_pairs(texts)          # boilerplate is judged over ALL pages, then filtered
    finally:
        overlap.NEAR_DUP = old
    return [d for d in found if (d["page_a"], d["page_b"]) in pairs and d["page_a"] in wanted]


TITLE_STOP = set("a an the and or of for to in on with what is are how vs best top guide complete software".split()) \
    | set(BRAND_WORDS) | {str(y) for y in range(2015, 2036)}


def _words(s):
    import html
    import re
    return {x for x in re.findall(r"[a-z0-9]+", html.unescape(s or "").lower()) if x not in TITLE_STOP}


def wrong_titles(conn, out_dir, log=print):
    """Pages whose <title> names ANOTHER page's topic: the main phrase of the title (before ':' ',' '|') contains
    all the words of another page's URL slug, but not this page's own slug. Catches a title copied from another
    page (e.g. a page about pricing carrying the title of the page about exports). Home and landing pages
    (one-segment paths with no slug match) show up too and are skipped by a person, not by the rule."""
    import re
    import html
    pages = conn.execute("SELECT url, title, h1 FROM pages WHERE http_status=200").fetchall()
    slugs = {u: _words(u.rstrip("/").split("/")[-1].replace("-", " ")) for u, _, _ in pages}
    out = []
    for u, t, h in pages:
        head = _words(re.split(r"\s[|–-]\s|:|,|\(|\?", html.unescape(t or ""))[0])
        if not slugs[u] or slugs[u] <= head:
            continue
        own = slugs[u] | _words(h)
        hits = [v for v, s in slugs.items() if v != u and len(s) >= 2 and s <= head and len(s) > len(own & head)]
        if hits:
            out.append({"page": u.replace(SITE, ""), "title": t, "h1": h,
                        "title_belongs_to": ", ".join(v.replace(SITE, "") for v in hits[:3])})
    with open(out_dir / "wrong-titles.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["page", "title", "h1", "title_belongs_to"])
        w.writeheader()
        w.writerows(out)
    log(f"titles that name another page's topic: {len(out)}")
    return out
