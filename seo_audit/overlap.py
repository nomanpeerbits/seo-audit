"""Two checks across the pages of a list:

1. Content duplication: pages whose own text (after removing the template text every page shares) is too alike,
   plus identical titles, meta descriptions and H1s.
2. Keyword cannibalisation: search queries where Google shows two or more of our pages (from gsc_queries),
   so the pages compete with each other instead of one strong page ranking.
"""
import re
from collections import Counter, defaultdict
from itertools import combinations

SHINGLE = 5                # words per shingle
BOILERPLATE_SHARE = 0.15   # a shingle on more than 15% of pages is template text, not page content
NEAR_DUP = 0.35            # Jaccard on page-own shingles at or above this = near-duplicate pair
CANNIBAL_MIN_QUERY = 20    # query needs at least this many impressions in total
CANNIBAL_MIN_SHARE = 0.15  # each competing page needs at least this share of the query's impressions


def _words(md):
    md = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md or "")      # markdown links -> their text
    md = re.sub(r"https?://\S+", " ", md)
    return re.findall(r"[a-z0-9]+", md.lower())


def shingles(text, k=SHINGLE):
    w = _words(text)
    return {hash(" ".join(w[i:i + k])) for i in range(max(0, len(w) - k + 1))}


def duplicate_pairs(texts):
    """texts: {url: text}. Returns (pairs, own_share) where own_share[url] = share of the page's text that is
    not template text and not found on any other page."""
    sh = {u: shingles(t) for u, t in texts.items()}
    df = Counter(s for v in sh.values() for s in v)
    limit = max(3, int(len(sh) * BOILERPLATE_SHARE))
    own = {u: {s for s in v if df[s] <= limit} for u, v in sh.items()}
    own_share = {u: (sum(1 for s in own[u] if df[s] == 1) / len(sh[u]) if sh[u] else 0.0) for u in sh}
    index = defaultdict(set)
    for u, v in own.items():
        for s in v:
            index[s].add(u)
    common = Counter()
    for s, us in index.items():
        if 1 < len(us) <= limit:
            for a, b in combinations(sorted(us), 2):
                common[(a, b)] += 1
    pairs = []
    for (a, b), n in common.items():
        union = len(own[a] | own[b])
        j = n / union if union else 0
        if j >= NEAR_DUP:
            pairs.append({"page_a": a, "page_b": b, "similarity": round(j, 2), "shared_passages": n})
    pairs.sort(key=lambda p: -p["similarity"])
    return pairs, own_share


def same_field(rows, field):
    """Groups of 2+ pages that share an identical, non-empty value in `field`."""
    g = defaultdict(list)
    for r in rows:
        v = (r.get(field) or "").strip().lower()
        if v:
            g[v].append(r["url"])
    return {v: us for v, us in g.items() if len(us) > 1}


def cannibal_queries(rows, min_total=CANNIBAL_MIN_QUERY, min_share=CANNIBAL_MIN_SHARE):
    """rows: dicts with url, query, impressions, clicks, position. Queries where 2+ pages each get a real share."""
    by_q = defaultdict(list)
    for r in rows:
        by_q[r["query"]].append(r)
    out = []
    for q, rs in by_q.items():
        total = sum(r["impressions"] for r in rs)
        if total < min_total:
            continue
        strong = sorted((r for r in rs if r["impressions"] >= min_share * total), key=lambda r: -r["impressions"])
        if len(strong) >= 2:
            out.append({"query": q, "total_impressions": total, "pages": strong})
    out.sort(key=lambda c: -c["total_impressions"])
    return out


def cannibal_pairs(conflicts):
    """Roll query conflicts up to page pairs: which two pages compete, on how many queries, how much traffic."""
    pairs = defaultdict(lambda: {"queries": [], "impressions": 0})
    for c in conflicts:
        for a, b in combinations(sorted(c["pages"], key=lambda r: r["url"]), 2):
            p = pairs[(a["url"], b["url"])]
            p["queries"].append((c["query"], c["total_impressions"], a, b))
            p["impressions"] += c["total_impressions"]
    out = []
    for (a, b), p in pairs.items():
        p["queries"].sort(key=lambda x: -x[1])
        out.append({"page_a": a, "page_b": b, "shared_queries": len(p["queries"]),
                    "shared_impressions": p["impressions"], "examples": p["queries"][:5]})
    out.sort(key=lambda x: -x["shared_impressions"])
    return out
