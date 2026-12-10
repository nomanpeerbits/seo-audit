"""The Fix checklist: one row per action, and every row carries its own evidence, so nobody has to jump between tabs.

Each row has: the page(s), its Google numbers (peak if set, before and after the drop), the searches it shows for
(before -> after), what is wrong today, our recommendation worked out from that data, the steps, who, how to check, and
notes saying where every number came from and when it was checked.

Rules that keep it honest:
  - "Not in Google" only when the live URL Inspection said so on build day (live.py). The Page indexing report is a
    snapshot and is never used alone.
  - "Google last crawled" comes from the live inspection when there is one.
  - Numbers come from Search Console pulls in data/gsc/; nothing is typed in by hand. Hand-read decisions (merges,
    refocus jobs) are quoted as such in the Notes.
"""
import re
from collections import defaultdict

from . import workbook_rows as R
from .live import is_indexed, when
from .site import (BRAND_WORDS, CMS, DECIDER, PERIODS, REDIRECTS_IN, ROOT_SITEMAP, SEARCH_COUNTRY, TEAM, UPDATE_NAME,
                   UPDATE_START, days, fmt_day, label, span)

WHO = TEAM
WIN = [(p, label(p)) for p in ("peak", "before", "after") if p in PERIODS]
GENERIC_H2 = re.compile(r"faq|frequently asked|conclusion|final verdict|final thoughts|summary|table of contents"
                        + "".join("|" + re.escape(w) for w in BRAND_WORDS), re.I)
GOOGLE = f"Google ({SEARCH_COUNTRY})" if SEARCH_COUNTRY else "Google"
AROUND = f"{fmt_day(PERIODS['before'][0], False)}–{fmt_day(PERIODS['after'][1])}"   # both windows, start to end
AROUND_DAYS = (PERIODS["after"][1] - PERIODS["before"][0]).days + 1
COLS = ["ID", "Priority", "Fix group", "Page / where", "Google numbers", "Searches it shows for (before → after)",
        "What is wrong today", "Our recommendation (from the data)", "What to do (step by step)", "Who",
        "How to check it is done", "Status", "Owner", "Done date", "Notes"]


# ---------------------------------------------------------------- evidence cells

def _n(v):
    return f"{v:,}" if isinstance(v, int) else ("–" if v is None else str(v))


def metrics(D, url, period):
    """(clicks, views, position) for one page and window: the page pull (every page, jump links added in), else the
    exact total read from the page's own report."""
    m = D.metrics.get((url, period))
    if m and m[1]:
        return m
    t = D.wintot.get((url, period))
    if t and t[3]:
        return t[0], t[1], t[2]
    return (0, 0, None) if (url, period) in D.wintot else (None, None, None)


def numbers(D, url, label=""):
    lines = [label] if label else []
    for per, name in WIN:
        c, i, p = metrics(D, url, per)
        lines.append(f"{name}: " + ("not in Google's top pages" if i is None else
                                    f"{_n(c)} click{'' if c == 1 else 's'}, {_n(i)} views" + (f", position {p}" if p else "")))
    _, a, pa = metrics(D, url, "before")
    _, b, pb = metrics(D, url, "after")
    ch = []
    if a and b is not None:
        ch.append(f"views {(b - a) / a:+.0%}")
    if pa and pb:
        ch.append(f"position {pb - pa:+.1f} ({'worse' if pb > pa else 'better'})")
    if ch:
        lines.append("Change after the drop: " + ", ".join(ch))
    return "\n".join(lines)


def _qmap(D, url, period):
    return {q: (i, c, p) for i, q, c, p in D.winq.get(url, {}).get(period, [])}


def searches(D, url, n=6, only=None):
    """Top searches by views before + after, as 'search: views @ position → views @ position'."""
    a, b = _qmap(D, url, "before"), _qmap(D, url, "after")
    qs = [q for q in set(a) | set(b) if only is None or q in only]
    if not qs:
        old = D.queries.get(url, [])
        if old:
            return f"{span('queries')} (views @ position):\n" + "\n".join(f"• {q}: {_n(i)} @ {round(p, 1)}" for i, q, c, p in old[:n])
        return "Google lists no searches for this page in either period (it hides rare searches)."
    qs.sort(key=lambda q: -((a.get(q, (0,))[0]) + (b.get(q, (0,))[0])))
    f = lambda d, q: f"{_n(d[q][0])} @ {round(d[q][2], 1)}" if q in d and d[q][2] else "–"  # noqa: E731
    return "\n".join(f"• {q}: {f(a, q)} → {f(b, q)}" for q in qs[:n])


def lost_searches(D, url, n=3):
    """Searches that cost the page most: views before x positions lost (or all views, if it vanished)."""
    a, b = _qmap(D, url, "before"), _qmap(D, url, "after")
    out = []
    for q, (i, c, p) in a.items():
        if q in b and b[q][2] and p:
            out.append((i * max(b[q][2] - p, 0), q, f"{q} (position {round(p, 1)} → {round(b[q][2], 1)}, {_n(i)} views before)"))
        elif q not in b and i >= 20:
            out.append((i * 20, q, f"{q} (gone after the drop; {_n(i)} views before at {round(p, 1)})"))
    out.sort(reverse=True)
    return [x[1] for x in out[:n] if x[0] > 0], [x[2] for x in out[:n] if x[0] > 0]


def shared(D, a_url, b_url, n=6):
    """Searches both pages show for (before + after), with each page's views and position."""
    qa = defaultdict(lambda: [0, 0.0])
    qb = defaultdict(lambda: [0, 0.0])
    for per in ("before", "after"):
        for q, (i, c, p) in _qmap(D, a_url, per).items():
            qa[q][0] += i
            qa[q][1] += i * (p or 0)
        for q, (i, c, p) in _qmap(D, b_url, per).items():
            qb[q][0] += i
            qb[q][1] += i * (p or 0)
    both = sorted(set(qa) & set(qb), key=lambda q: -(qa[q][0] + qb[q][0]))
    pos = lambda d, q: round(d[q][1] / d[q][0], 1) if d[q][0] else None  # noqa: E731
    lines = [f"• {q}: {R.short(a_url)} {_n(qa[q][0])} @ {pos(qa, q)} | {R.short(b_url)} {_n(qb[q][0])} @ {pos(qb, q)}"
             for q in both[:n]]
    va, vb = sum(qa[q][0] for q in both), sum(qb[q][0] for q in both)
    wa = sum(qa[q][1] for q in both) / va if va else None
    wb = sum(qb[q][1] for q in both) / vb if vb else None
    own_b = sorted(set(qb) - set(qa), key=lambda q: -qb[q][0])
    return {"n": len(both), "lines": lines, "pos_a": round(wa, 1) if wa else None, "pos_b": round(wb, 1) if wb else None,
            "views_a": va, "views_b": vb, "share_b": vb / sum(v[0] for v in qb.values()) if qb else 0,
            "own_b": [(q, qb[q][0], pos(qb, q)) for q in own_b[:3]], "has_data": bool(qa) and bool(qb)}


def main_search(D, url):
    """The page's search with the most views before + after the drop; else the long search window; else its address."""
    tot = defaultdict(int)
    for per in ("before", "after"):
        for q, (i, c, p) in _qmap(D, url, per).items():
            tot[q] += i
    if tot:
        return max(tot, key=tot.get)
    old = D.queries.get(url, [])
    return old[0][1] if old else url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")   # its topic, from the address


def links_in(D, url, indexed_only=False):
    rows = [(s, a, m) for s, a, m in D.inlinks.get(url, []) if s != url and m and not s.rstrip("/").endswith("/sitemap")]
    if indexed_only:
        rows = [r for r in rows if (D.index.get(r[0]) or ("",))[0] == "Indexed"]
    seen, out = set(), []
    for s, a, m in rows:
        if s not in seen:
            seen.add(s)
            out.append((s, a))
    return out


def link_sources(D, url, n=3):
    """Indexed pages in the same topic group with the most views that do not link to the page yet."""
    have = {s for s, _ in links_in(D, url)}
    grp = (D.dates.get(url) or {}).get("cluster")
    cands = [(metrics(D, u, "before")[1] or 0, u) for u, d in D.dates.items()
             if d.get("cluster") == grp and u != url and u not in have and (D.index.get(u) or ("",))[0] == "Indexed"]
    return [u for v, u in sorted(cands, reverse=True)[:n] if v]


def sections_only_on(D, b_url, a_url):
    words = lambda s: set(re.findall(r"[a-z0-9]+", s.lower())) - {"the", "a", "to", "and", "of", "for", "what", "is", "you"}  # noqa: E731
    a = [words(h) for h in D.h2.get(a_url, [])]
    out = []
    for h in D.h2.get(b_url, []):
        if GENERIC_H2.search(h):
            continue
        w = words(h)
        if w and not any(len(w & x) / len(w) >= 0.5 for x in a):
            out.append(h)
    return out


def index_note(D, url):
    lv = D.live.get(url)
    if lv:
        return (f"Index: live URL Inspection {when(lv)}: {lv['verdict']}"
                + (f" ({lv['coverage']})" if lv["coverage"] and not is_indexed(lv["verdict"]) else "")
                + (f"; Google last crawled {lv['last_crawl']}" if lv["last_crawl"] else "") + ".")
    st, cr = D.index.get(url) or ("", "")
    return f"Index: Google's Page indexing report (as of {D.report_date or 'its last update'}): {st or 'not listed'}." if st else ""


def page_facts_line(D, url):
    p, dt = D.pages.get(url, {}), D.dates.get(url, {})
    bits = []
    if p.get("words"):
        bits.append(f"{p['words']:,} words")
    if url in D.own_share:
        bits.append(f"{D.own_share[url]:.0%} of its own text is on no other page")
    if dt.get("published"):
        bits.append(f"published {dt['published'][:10]}")
    if dt.get("updated"):
        bits.append(f"updated {dt['updated'][:10]}")
    return "; ".join(bits)


DATA_NOTE = ("Numbers: Search Console, web search, all countries. 'Views' = times shown (impressions). "
             f"Searches: every search Google listed for the page in each {days('before')}-day window; "
             "Google hides rare searches, so they add up to less than the page total.")


def checked(D, what="crawl"):
    """'the crawl of 9 Apr 2026': the day the data was actually gathered, read from the database."""
    return f"the {what} of {D.crawl_day}" if D.crawl_day else f"the {what}"


def _row(prio, group, where, nums, srch, wrong, rec, todo, who, check, notes):
    return {"Priority": prio, "Fix group": group, "Page / where": where, "Google numbers": nums,
            "Searches it shows for (before → after)": srch, "What is wrong today": wrong,
            "Our recommendation (from the data)": rec, "What to do (step by step)": todo, "Who": _who(who),
            "How to check it is done": check, "Notes": notes}


class InputError(ValueError):
    """A hand-written file in data/ has a value the tool cannot use. The message says which file, row and value."""


def _who(who):
    if who in WHO:
        return WHO[who]
    if who in WHO.values():
        return who
    raise InputError(f"'{who}' is not a team key. Use one of: {', '.join(WHO)} (the names are set in [team] in audit.toml).")


def _hand_rows(D, name):
    """Rows of a hand-written CSV in data/, checked: every row needs priority, where, wrong, todo, who, check."""
    need = ("priority", "where", "wrong", "todo", "who", "check")
    rows = R._csv(D.d / name)
    for n, r in enumerate(rows, 2):
        missing = [k for k in need if not (r.get(k) or "").strip()]
        if missing:
            raise InputError(f"data/{name}, row {n}: empty or missing column(s) {', '.join(missing)}.")
        if r["priority"] not in ("High", "Medium", "Low"):
            raise InputError(f"data/{name}, row {n}: priority '{r['priority']}' must be High, Medium or Low.")
        try:
            _who(r["who"])
        except InputError as e:
            raise InputError(f"data/{name}, row {n}: {e}") from None
    return rows


def _steps(items):
    return "\n".join(f"{i}. {s}" for i, s in enumerate(items, 1))


# ---------------------------------------------------------------- groups

def technical_cause(cov, lv, url, uc, gc):
    """A not-indexed status with a technical cause -> (recommendation, steps, who), or None when the cause is the content
    (Crawled / Discovered - currently not indexed). Decided from Google's own words in the live inspection."""
    c = (cov or "").lower()
    if "noindex" in c or (lv.get("indexing_allowed") or "").lower().startswith("no"):
        return ("The page tells Google not to index it (a 'noindex' in its robots meta tag or X-Robots-Tag header). If it "
                "should be in Google, remove the noindex; if it should not, take it out of the sitemap.",
                ["Open the page source and the response headers; find 'noindex'.",
                 f"Remove it in {CMS or 'the CMS'} or the server settings, or remove the page from the sitemap."], "dev")
    if "robots.txt" in c or (lv.get("crawl_allowed") or "").lower().startswith("no"):
        return ("robots.txt stops Google from reading the page, so it cannot be indexed on its content.",
                ["Find the robots.txt rule that matches this address.",
                 "Allow it (or remove the page from the sitemap if it should stay private)."], "dev")
    if "soft 404" in c:
        return ("Google thinks the page is empty or an error page even though it answers 200 (a 'soft 404'). Usually the "
                "content is too thin, loads only with JavaScript, or says 'not found'.",
                ["Open the page as Google: Search Console → URL Inspection → View tested page.",
                 "Make sure the main text is in the HTML and the page has real content; or return a real 404 and remove it "
                 "from the sitemap."], "dev")
    if "not found (404)" in c or "server error" in c or "redirect error" in c or "access denied" in c or "403" in c:
        return (f"Google could not fetch the page ({cov}). Page fetch: {lv.get('page_fetch') or '?'}.",
                ["Open the address in a browser and with curl -I; fix the error (or the redirect chain).",
                 "If the page is gone on purpose, 301 it to the closest live page and remove it from the sitemap."], "dev")
    if "page with redirect" in c:
        return ("The address redirects, so Google indexes the target instead. That is fine if the redirect is intended; "
                "the sitemap and internal links should then use the final address.",
                ["Replace this address with the redirect target in the sitemap and in internal links."], "dev")
    if "duplicate" in c or "alternate page" in c or (gc.startswith("http") and gc != url):
        other = gc if gc.startswith("http") and gc != url else (uc if uc and uc != url else "another page")
        return (f"Google treats it as a copy of {other} and indexes that one instead (your canonical: {uc or 'not set'}; "
                f"Google's choice: {gc or '?'}). Either merge the two pages, or make this one clearly different and set "
                "its canonical to itself.",
                [f"Compare the page with {other}: which one should rank?",
                 "If the other: 301 this page to it and update internal links. If this one: give it its own content and a "
                 "self-referencing canonical."], "content")
    return None


def not_indexed(D, pages):
    rows = []
    for p in pages:
        url = p["URL"]
        lv = D.live.get(url)
        if p["Our recommendation"] != "Fix now: not in Google" or not lv or is_indexed(lv["verdict"]):
            continue
        pg, dt = D.pages[url], D.dates.get(url, {})
        lin = links_in(D, url, indexed_only=True)
        cov = (lv["coverage"] or "").replace("Page is not indexed: ", "")
        crawled = lv["last_crawl_date"] or ""
        never = not crawled or cov.startswith(("Discovered", "URL is unknown"))
        upd = (dt.get("updated") or "")[:10]
        main = main_search(D, url)
        wrong = [f"Live check {when(lv)}: '{lv['verdict']}' ({cov}). " +
                 ("Google has never crawled it." if never else f"Google last crawled it {lv['last_crawl']}.")]
        uc, gc = (lv.get("user_canonical") or "").strip(), (lv.get("google_canonical") or "").strip()
        own_canon = uc in ("", url) and (gc in ("", url, "Inspected URL") or not gc.startswith("http"))
        tech = technical_cause(cov, lv, url, uc, gc)
        if not never:
            blocks = (f"crawl allowed: {lv['crawl_allowed'] or '?'}, page fetch: {lv['page_fetch'] or '?'}, indexing "
                      f"allowed: {lv['indexing_allowed'] or '?'}, ")
            canon = "canonical is itself" if own_canon else f"canonical: yours {uc or 'not set'}, Google's choice {gc or '?'}"
            wrong.append(("What Google saw: " if tech else "Nothing technical blocks it: ") + blocks + canon + ".")
        wrong += [page_facts_line(D, url) + ".",
                  f"Linked from {len(lin)} indexed page(s) in the article text" +
                  (": " + ", ".join(R.short(s_) for s_, _ in lin[:4]) + (" …" if len(lin) > 4 else "") if lin else "") + "."]
        rec, todo = [], []
        dup = D.facts.get(url, {}).get("near_copy") or []
        src = link_sources(D, url) if len(lin) < 3 or never else []
        if tech:
            t_rec, t_todo, t_who = tech
            rows.append(_row("High", "Pages not in Google's index (checked live)", url, numbers(D, url), searches(D, url),
                             "\n".join(wrong), t_rec, _steps(t_todo + [
                                 "In Search Console: URL Inspection → this address → 'Test live URL' to confirm, then "
                                 "'Request indexing' (once, after the fix)."]), t_who,
                             "Search Console URL Inspection says 'URL is on Google'.", index_note(D, url) + " " + DATA_NOTE))
            continue
        if never:
            rec.append(f"Google has not crawled it yet, although it is in the sitemap and linked from {len(lin)} indexed "
                       "page(s). So it is not about the text: Google does not yet see it as worth a visit. Strong links "
                       "from pages Google visits often are the fastest fix.")
        if pg["words"] is not None and pg["words"] < R.THIN_WORDS:
            rec.append(f"Too short to be indexed ({pg['words']} words). Expand it into a full page, or merge it into the "
                       "closest fuller page and 301 it.")
            todo += ["Decide: expand (600+ words of its own) or merge.", "If merging: move what is useful and add a 301."]
        elif dup:
            rec.append(f"Most of its own text is the same as {dup[0]}: Google keeps one of them. Rewrite this page around "
                       "its own setup, examples and FAQs, or merge it into that page.")
            todo.append(f"Rewrite the parts it shares with {dup[0].split(' (')[0]} (examples, steps, FAQs for this case only).")
        elif url in D.own_share and D.own_share[url] < 0.6:
            rec.append(f"Only {D.own_share[url]:.0%} of its text is its own; the rest repeats the template other pages use. "
                       "Google often leaves look-alike pages out. Add sections only this page can have.")
            todo.append("Add 2–3 sections only this page has: real steps with screenshots, worked examples, "
                        "and FAQs people ask about this exact case.")
        elif not never:
            upd_txt = f"during or after {UPDATE_NAME} (from {fmt_day(UPDATE_START, False)})" if UPDATE_NAME else "after the drop began"
            when_txt = (f"Google crawled it on {crawled}, {upd_txt}, and left it out"
                        if crawled >= UPDATE_START.isoformat() else f"Google last crawled it on {crawled} and left it out")
            rec.append(f"{when_txt}. The page is long and mostly its own text, so this is Google judging it less useful "
                       f"than the pages it shows instead, not a technical fault. Make it clearly the best answer for "
                       f"'{main}'.")
            todo += [f"Search {GOOGLE} for '{main}' and read the top 3 results.",
                     "Add what they cover and this page lacks; cut padded or repeated sections; put the direct answer first.",
                     "Add first-hand proof: your own screenshots, a real example, steps you have tested."]
        if src:
            todo.append("Add a link to it in the text of: " + "; ".join(R.short(s_) for s_ in src) +
                        " (indexed, same topic, most views; they do not link to it yet), with link text like "
                        f"'{main}'.")
        elif len(lin) < 2:
            rec.append(f"Only {len(lin)} indexed page(s) link to it.")
        if upd and crawled and upd > crawled:
            rec.append(f"It changed on {upd}, after Google's last crawl ({crawled}); Google has not seen the new version.")
        _, b, pos = metrics(D, url, "after")
        if b:
            rec.append(f"Google still showed it {_n(b)} times after the drop (position {pos}) before leaving it out, "
                       "so the topic has demand: worth fixing rather than removing.")
        todo.append("In Search Console: URL Inspection → this address → 'Request indexing' (once, after the changes).")
        rows.append(_row("High", "Pages not in Google's index (checked live)", url, numbers(D, url), searches(D, url),
                         "\n".join(wrong), " ".join(rec), _steps(todo), "content",
                         "Search Console URL Inspection says 'URL is on Google'.",
                         index_note(D, url) + " " + DATA_NOTE))
    return rows


def merges(D):
    rows = []
    for r in D.reviewed.values():
        if not r["reviewed_action"].startswith("MERGE"):
            continue
        a, b = R.full(r["keep_page"]), R.full(r["other_page"])
        s = shared(D, a, b)
        _, va, _ = metrics(D, a, "after")
        _, vb, _ = metrics(D, b, "after")
        ta = sum(x or 0 for x in (metrics(D, a, "before")[1], va))
        tb = sum(x or 0 for x in (metrics(D, b, "before")[1], vb))
        if s["has_data"] and s["n"]:
            n_sh, pa_, pb_, share = s["n"], s["pos_a"], s["pos_b"], s["share_b"]
            src = "searches before + after the drop"
        else:   # fall back to the long-window searches the pair was read with
            n_sh, pa_, pb_ = int(r["shared_searches"]), float(r["keep_pos_on_shared"]), float(r["other_pos_on_shared"])
            share = int(r["shared_search_impressions"]) / max(int(r["other_page_impressions"] or 1), 1) if r.get("other_page_impressions") else None
            src = f"searches {span('queries')}"
        more_views, better_pos = ta >= tb, (pa_ or 99) < (pb_ or 99)
        facts = (f"{r['keep_page']} had {_n(ta)} views vs {_n(tb)} for {r['other_page']} ({AROUND}); on their {n_sh} "
                 f"shared searches ({src}) the positions are {pa_} vs {pb_}"
                 + (f", and {share:.0%} of {r['other_page']}'s search views are on searches both pages get" if share else "") + ". ")
        if more_views and better_pos:
            rec = facts + f"Both point the same way: keep {r['keep_page']}, merge the other into it."
        elif better_pos:
            rec = (facts + f"Mixed: {r['keep_page']} ranks better on the shared searches but gets fewer views overall. "
                   f"Keeping it is still sound if the merged page carries over {r['other_page']}'s own searches (step 2); "
                   f"otherwise keep {r['other_page']} instead. {DECIDER} to confirm.")
        else:
            rec = (facts + f"The data favours {r['other_page']}: consider keeping it instead. {DECIDER} to confirm before merging.")
        only_b = sections_only_on(D, b, a)
        lin = [x for x in links_in(D, b) if x[0] != a]
        self_link = any(x[0] == a for x in links_in(D, b))
        todo = [f"Copy into {r['keep_page']} the sections only {r['other_page']} has: " +
                ("; ".join(f"'{h}'" for h in only_b[:6]) if only_b else "none found by heading; check the text once") + ".",
                f"Add its best own searches to the kept page's headings or FAQ: " +
                ("; ".join(f"'{q}' ({_n(v)} views @ {p})" for q, v, p in s["own_b"]) if s["own_b"] else "none listed") + ".",
                f"Unpublish {r['other_page']} and add a 301 from it to {r['keep_page']} (Redirects tab).",
                f"Change the {len(lin)} internal link(s) to {r['other_page']} so they point to {r['keep_page']}" +
                (": on " + ", ".join(R.short(x) for x, _ in lin[:8]) + (" …" if len(lin) > 8 else "") if lin else "") + "." +
                (f" On {r['keep_page']} itself, remove the link to {r['other_page']}." if self_link else ""),
                f"Request indexing for {r['keep_page']} in Search Console."]
        rows.append(_row("High", "Merge pages that cover the same topic", f"{b} → {a}",
                         numbers(D, a, f"KEEP {r['keep_page']}") + "\n\n" + numbers(D, b, f"REMOVE {r['other_page']}"),
                         (f"{s['n']} shared searches (views @ position, before + after):\n" + "\n".join(s["lines"]))
                         if s["n"] else searches(D, b),
                         f"Both pages target the same searches. Kept page: \"{_title(D, a)}\". "
                         f"Removed page: \"{_title(D, b)}\".",
                         rec, _steps(todo), "content", f"Opening {r['other_page']} lands on {r['keep_page']} in one jump.",
                         f"Read by hand (titles, H1, H2 outline, shared searches): {r['why (read: titles, H1, H2 outline, shared searches)']}. "
                         + index_note(D, a) + " " + DATA_NOTE))
    return rows


def refocus(D):
    rows = []
    for r in D.reviewed.values():
        if r["reviewed_action"].startswith("MERGE"):
            continue
        a, b = R.full(r["keep_page"]), R.full(r["other_page"])
        s = shared(D, a, b)
        pa, pb = D.pages.get(a, {}), D.pages.get(b, {})
        own = s["own_b"]
        top_shared = s["lines"][0].split(":")[0].lstrip("• ") if s["lines"] else ""
        todo = [f"Follow the decision in 'Our recommendation': it says which page owns which searches.",
                f"Check both titles and H1s against it. {r['keep_page']}: title \"{pa.get('title')}\", H1 \"{pa.get('h1')}\". "
                f"{r['other_page']}: title \"{pb.get('title')}\", H1 \"{pb.get('h1')}\". Each page's title and H1 should name "
                "only the searches it owns.",
                "Link the two pages to each other once, using the other page's main search as the link text"
                + (f" (for example '{top_shared}')" if top_shared else "") + ".",
                "Request indexing for both pages."]
        if own:
            todo.insert(2, f"{r['other_page']} also has searches of its own; keep them in its title, H1 or FAQ: "
                        + "; ".join(f"'{q}'" for q, v, pos in own) + ".")
        rec = (r["why (read: titles, H1, H2 outline, shared searches)"] + ". "
               + (f"Data: Google showed both pages for {s['n']} searches (before + after the drop); position on them "
                  f"{s['pos_a']} for {r['keep_page']} vs {s['pos_b']} for {r['other_page']}." if s["n"] else
                  f"Data (searches {span('queries')}): {r['shared_searches']} shared searches; position {r['keep_pos_on_shared']} "
                  f"for {r['keep_page']} vs {r['other_pos_on_shared']} for {r['other_page']}."))
        rows.append(_row("Medium", "Refocus pages that compete", f"{a} and {b}",
                         numbers(D, a, f"PAGE A {r['keep_page']}") + "\n\n" + numbers(D, b, f"PAGE B {r['other_page']}"),
                         (f"{s['n']} shared searches (views @ position, before + after):\n" + "\n".join(s["lines"]) +
                          ("\nOwn searches of the page to refocus: " + "; ".join(f"{q} ({_n(v)} @ {p})" for q, v, p in own) if own else ""))
                         if s["n"] else searches(D, b),
                         f"Google shows both pages for the same searches, so it splits the ranking between them.",
                         rec, _steps(todo), "content",
                         "In 2–3 months, Search Console shows one page per shared search (Competing searches tab).",
                         "Decision read by hand. " + index_note(D, b) + " " + DATA_NOTE))
    return rows


def _title(D, url):
    return (D.pages.get(url) or {}).get("title") or "(not in the crawl: run 'seo-audit all' again)"


COMPARISON_GROUPS = ("competitor", "comparison", "alternative", " vs ")


def competitor_sets(D, pages):
    """Rows from data/extra-fixes.csv, with the totals of the comparison topic groups: groups whose name starts with
    'competitor', 'comparison' or 'alternative', or contains ' vs '."""
    out = []
    comp = [p["URL"] for p in pages if (lambda g: g.startswith(COMPARISON_GROUPS[:3]) or COMPARISON_GROUPS[3] in g)(
        (p["Topic group"] or "").lower())]
    tot = lambda per: [sum((metrics(D, u, per)[k] or 0) for u in comp) for k in (0, 1)]  # noqa: E731
    lost = sorted(((metrics(D, u, "before")[1] or 0) - (metrics(D, u, "after")[1] or 0), u) for u in comp)[::-1][:6]
    for r in _hand_rows(D, "extra-fixes.csv"):
        (c1, v1), (c2, v2) = tot("before"), tot("after")
        nums = (f"All {len(comp)} pages in the comparison topic groups ({sum(1 for u in comp if R.is_article(u))} articles) together:\nBefore the drop: {_n(c1)} clicks, {_n(v1)} views\n"
                f"After the drop: {_n(c2)} clicks, {_n(v2)} views\nLost most views:\n" +
                "\n".join(f"• {R.short(u)}: {_n(metrics(D, u, 'before')[1])} → {_n(metrics(D, u, 'after')[1])}" for d, u in lost if d > 0))
        out.append(_row(r["priority"], "Competitor page sets", r["where"], nums,
                        "See each competitor page's own row in this checklist (merge, refocus or improve).",
                        r["wrong"], "Fewer, stronger comparison pages with proof a reader can check (the date each fact was "
                        "checked, screenshots, links to the original sources).",
                        r["todo"].replace("\\n", "\n"), r["who"], r["check"],
                        "Decision written after reading the competitor pages by hand. " + DATA_NOTE))
    return out


def dead_redirects(D):
    out = []
    outside = {r["url"]: r for r in D.outside}
    for r in R.redirects(D):
        if r["When"] != "Now":
            continue
        old, new = r["Old address (redirect from)"], r["New address (redirect to)"]
        o = outside.get(old) or outside.get(old.rstrip("/")) or {}
        nums = (f"Old address: {_n(int(o.get('clicks_5windows') or 0))} clicks, {_n(int(o.get('impressions_5windows') or 0))} views "
                f"in the periods it appeared ({o.get('windows') or 'not in the Performance report'}); Google status: "
                f"{o.get('google_index_status') or 'not listed'}.\n\n" + numbers(D, new, f"Target {R.short(new)}"))
        out.append(_row("Medium", "Redirect dead addresses", f"{old} → {new}", nums, "–", r["Why"],
                        f"A 301 sends anyone (and any ranking signal) still arriving at the old address to the live page.",
                        f"Add a 301 from {R.short(old)} to {R.short(new)} ({REDIRECTS_IN}).", "dev",
                        "The old address lands on the new page in one jump.",
                        "Status of the old address checked live (outside-sitemap check). " + index_note(D, new)))
    return out


def internal_links_rows(D):
    out = []
    by = defaultdict(list)
    for r in R.internal_links(D):
        by[(r["Problem"], r["Link points to"], r["Change the link to"])].append(r)
    for (prob, tgt, new), rs in by.items():
        where = "; ".join(sorted({R.short(r["On this page"]) for r in rs}))
        out.append(_row("High" if prob.startswith("Broken") else "Medium", "Fix internal links", where,
                        numbers(D, R.full(where.split("; ")[0])), "–",
                        f"{prob}: {len(rs)} link(s) with the text " + "; ".join(f"'{r['Link text']}'" for r in rs[:3]) +
                        f" point to {tgt}.", "Link straight to the final address: one less jump for Google and readers.",
                        f"Change each link to {new}.", "content", "Re-run the link check: no row left for this address.",
                        f"Links read from {checked(D)}; every target checked live the same day."))
    return out


def thin_and_copies(D, pages):
    out = []
    for p in pages:
        if p["Our recommendation"] != "Rewrite: thin page":
            continue
        url = p["URL"]
        _, a, _ = metrics(D, url, "before")
        _, b, _ = metrics(D, url, "after")
        has = bool(_qmap(D, url, "before") or _qmap(D, url, "after"))
        seen = (a or 0) + (b or 0)
        rec = (f"Expand it: Google showed it {_n(seen)} times in the {AROUND_DAYS} days around the drop"
               + (" for the searches listed" if has else "") + ", so the topic has an audience; a full page can win it."
               if seen >= 200 or has else
               f"Merge it into the fullest page on the same topic and 301 it: Google showed it only {_n(seen)} times in the "
               f"{AROUND_DAYS} days around the drop, so there is little to lose.")
        out.append(_row("Medium", "Thin and template pages", url, numbers(D, url), searches(D, url), p["Why"] + " " +
                        page_facts_line(D, url) + ".", rec,
                        _steps(["Expand: write it in full (what a reader needs to act: steps, examples, FAQs), 600+ words of its own; "
                                "or merge: move what is useful into the fuller page and add a 301.",
                                "Request indexing after the change."]), "content",
                        "The page has 600+ words of its own, or forwards to the fuller page.",
                        index_note(D, url) + f" Word count from {checked(D)}. " + DATA_NOTE))
    for d in R.duplicates(D):
        if d["Type"] != "Near-copy pages":
            continue
        a, b = d["Page A"], d["Page B"]
        ta, tb = (sum((metrics(D, u, per)[1] or 0) for per in ("before", "after")) for u in (a, b))
        keep, other = (a, b) if ta >= tb else (b, a)
        out.append(_row("Medium", "Thin and template pages", f"{a} and {b}",
                        numbers(D, a, R.short(a)) + "\n\n" + numbers(D, b, R.short(b)), searches(D, other),
                        d["What we found"], f"Keep {R.short(keep)} as is ({_n(max(ta, tb))} views vs {_n(min(ta, tb))}, "
                        f"{AROUND}); rewrite {R.short(other)} with content specific to it.", d["What to do"], "content",
                        "Re-run the duplicate check: under 30% the same.",
                        f"Text compared from {checked(D)}, menus and footer left out. " + DATA_NOTE))
    tmpl = [p for p in R.duplicates(D) if p["Type"] == "Shared template sections"]
    tpages = sorted({R.short(u) for p in tmpl for u in (p["Page A"], p["Page B"])})
    if tmpl:
        out.append(_row("Low", "Thin and template pages", f"{len(tpages)} template pages: " + ", ".join(tpages),
                        "–", "–", f"These pages are built on shared templates: {len(tmpl)} pairs share 15–29% of their own text.",
                        "Normal for template pages, but each needs more of its own content to stand out.",
                        "When each page is next updated, add sections specific to it: its own setup steps, screenshots, "
                        "examples and FAQs. Start with the pages that get the most views.", "content",
                        "Duplicate content tab: the pair drops below 15%.", f"Text compared from {checked(D)}."))
    return out


def honest_dates(D, pages):
    """Pages 'updated' on a day when many other pages were too (dates.py flags these days): a bulk save, not real edits?"""
    bulk = sorted(u for u, issues in D.date_issues.items() if any(r["issue"] == "bulk_update_day" for r in issues))
    if not bulk:
        return []
    when_ = sorted({(D.dates.get(u) or {}).get("updated", "")[:10] for u in bulk} - {""})
    days_txt = ", ".join(when_[:6]) + (" …" if len(when_) > 6 else "")
    arts = [p["URL"] for p in pages if R.is_article(p["URL"])]

    def grp(us):
        a = sum(metrics(D, u, "before")[1] or 0 for u in us)
        b = sum(metrics(D, u, "after")[1] or 0 for u in us)
        return a, b
    a1, b1 = grp(bulk)
    rest = [u for u in arts if u not in bulk]
    a2, b2 = grp(rest)
    nums = (f"{len(bulk)} pages updated on {days_txt}: {_n(a1)} views before the drop → {_n(b1)} after ({(b1 - a1) / a1:+.0%})\n"
            f"The other {len(rest)} articles: {_n(a2)} → {_n(b2)} ({(b2 - a2) / a2:+.0%})" if a1 and a2 else "–")
    worse = bool(a1 and a2 and (b1 / a1) < (b2 / a2))
    rec = (f"The bulk-dated pages {'fell more' if worse else 'held up better'} ({(b1 - a1) / a1:+.0%}) than the other articles "
           f"({(b2 - a2) / a2:+.0%}), so the dates {'may be part of the problem' if worse else 'do not explain the drop'}. "
           "Either way, only move the date when the content changes." if a1 and a2 else
           "Only move the date when the content changes.")
    return [_row("Medium", "Honest 'updated' dates", f"{len(bulk)} pages (filter All pages → Updated = {days_txt})",
                 nums, "–", f"{len(bulk)} pages show an updated date on the same few days ({days_txt}), each shared by many "
                 "pages. We could not compare the older versions, so we cannot tell whether the content changed. If only "
                 "the date changed, Google treats it as a false freshness signal.",
                 rec, _steps(["Change the 'updated' date only when the content really changed (new facts, sections or examples).",
                              "Check whether a plugin or bulk action changes dateModified on save; switch that off.",
                              "For the next refreshes, change the content first, then the date."]), "content",
                 "dateModified in the page's structured data only moves when the text changes.",
                 f"{DECIDER} to confirm whether these days were a real refresh; delete this row if they were. Dates read "
                 f"from the pages' structured data, {checked(D)}. " + DATA_NOTE)]


def mobile_speed(D):
    """From data/core-web-vitals.json, saved by hand from Search Console's Core Web Vitals report (it has no API):
    {"updated": "YYYY-MM-DD", "mobile": {"good": 10, "needs_improvement": 40, "poor": 0},
     "desktop": {"good": 50, "needs_improvement": 0, "poor": 0}, "issue": "LCP longer than 2.5 s"}"""
    import json
    f = D.d / "core-web-vitals.json"
    if not f.exists():
        return []
    c = json.loads(f.read_text(encoding="utf-8"))
    m, d = c.get("mobile", {}), c.get("desktop", {})
    slow = (m.get("needs_improvement") or 0) + (m.get("poor") or 0)
    if not slow:
        return []
    total = slow + (m.get("good") or 0)
    return [_row("Medium", "Mobile page speed", f"All page templates ({total} pages in Google's Core Web Vitals report)",
                 f"Core Web Vitals (real Chrome users{', updated ' + c['updated'] if c.get('updated') else ''}): mobile "
                 f"{m.get('good', 0)} 'Good', {m.get('needs_improvement', 0)} 'Needs improvement', {m.get('poor', 0)} 'Poor'; "
                 f"desktop {d.get('good', 0)} 'Good', {d.get('needs_improvement', 0)} 'Needs improvement', {d.get('poor', 0)} 'Poor'.",
                 "–", f"On phones, {slow} of {total} pages are slower than Google's 'good' line"
                 + (f" ({c['issue']})" if c.get("issue") else "") + ". It holds every page back on mobile.",
                 "Fix the slowest element once in the shared templates (home page, article template); every page gains.",
                 _steps(["Run PageSpeed Insights (mobile) on the home page and one article; note the LCP element.",
                         "Usually: load the first image with priority (fetchpriority=high), in WebP/AVIF at the right size, "
                         "and preload the main font only.",
                         "Cut JavaScript that runs before the first content appears.",
                         "In Search Console, click 'Validate fix' on the issue."]), "dev",
                 "Core Web Vitals (mobile) shows pages moving to 'Good' over the next 28 days.",
                 "From Search Console's Core Web Vitals report (data/core-web-vitals.json).")]


def improve(D, pages):
    out = []
    for p in pages:
        if p["Our recommendation"] not in ("Refresh content", "Improve: lost ranking after the drop"):
            continue
        url = p["URL"]
        qs, lost = lost_searches(D, url)
        main = qs[0] if qs else p[R.MAIN_SEARCH]
        comp = D.facts.get(url, {}).get("competes", [])
        rec = []
        if lost:
            rec.append("It lost most on: " + "; ".join(lost) + ". Those searches are where to win back ground first.")
        else:
            rec.append(f"Main search: '{main}'." if main else "")
        if comp:
            rec.append("Our own pages that compete for its searches: " + "; ".join(comp[:3]) + " (see Competing pages).")
        rec.append(page_facts_line(D, url).capitalize() + ".")
        todo = [f"Search {GOOGLE} for '{main}' and read the top 3 results." if main else
                f"Search {GOOGLE} for the page's main search and read the top 3 results.",
                "Add what they have and this page lacks; cut repeated or padded sections.",
                "Add first-hand proof: your own screenshots, real numbers, steps you have tested.",
                "Update the date only after the content changed, then request indexing."]
        out.append(_row("Medium", "Improve pages that lost ranking", url, numbers(D, url), searches(D, url), p["Why"],
                        " ".join(rec), _steps(todo), "content",
                        f"Search Console: position for '{main}' improves over the next weeks." if main else
                        "Search Console: position improves over the next weeks.",
                        index_note(D, url) + " " + DATA_NOTE))
    return out


SMALL_STEPS = {"Title": f"Shorten the SEO title in {CMS} to under 60 characters; keep the main search at the start.",
               "Meta description": f"Shorten the meta description in {CMS} to 120–155 characters.",
               "No meta description": f"Write a meta description of 120–155 characters in {CMS}.",
               "No H1": "Add one H1 heading that names the page topic.",
               "Date shown on the page differs from the real updated date": "Make the date printed on the page the same as the real updated date (template).",
               "Updated after Google's last visit": "Request indexing in Search Console so Google sees the update.",
               "Google has not visited for over 60 days": "Link to the page from a well-visited article and request indexing.",
               "No updated date": "Show and mark up the updated date (dateModified).",
               "No published date": "Add the published date to the page's structured data.",
               "No language set on the page": "Add lang=\"en\" (or the page's language) to the <html> tag in the page template.",
               "Sitemap date differs from the page's updated date": "Make the sitemap's lastmod follow the page's real updated date.",
               "images without alt text": "Add a short alt text describing each image.",
               "H1 headings": "Keep one H1; change the others to H2."}


def _detail(D, label_, url):
    p, dt = D.pages.get(url, {}), D.dates.get(url, {})
    lv = D.live.get(url)
    crawl = (lv or {}).get("last_crawl_date") or (D.index.get(url) or ("", ""))[1] or "?"
    src = "live" if lv else "report"
    if label_ == "Title":
        return f"{R.short(url)}: \"{p.get('title')}\" ({p.get('title_len')} characters)"
    if label_ == "Meta description":
        return f"{R.short(url)}: {p.get('meta_len')} characters"
    if label_.startswith("Updated after"):
        return f"{R.short(url)}: updated {(dt.get('updated') or '')[:10]}, Google last crawled {crawl} ({src})"
    if label_.startswith("Google has not visited"):
        return f"{R.short(url)}: Google last crawled {crawl} ({src})"
    return R.short(url)


def small_fixes(D, pages):
    small = defaultdict(list)
    for p in pages:
        for s_ in p["Issues on this page"].split("\n"):
            if s_ and not s_.startswith(("Thin page", "Not updated", "Title still shows")):
                small[re.sub(r"^\d+ ", "", s_.split(" (")[0].split(" is ")[0])].append(p["URL"])
    out = []
    for label_, urls in sorted(small.items(), key=lambda x: -len(x[1])):
        live_n = sum(1 for u in urls if u in D.live)
        crawl_note = (f"Crawl dates: live URL Inspection for {live_n} of {len(urls)} pages"
                      + (f"; the rest from Google's Page indexing report (as of {D.report_date})." if live_n < len(urls) else "."))
        out.append(_row("Low", "Small page fixes", f"{len(urls)} page(s), listed in 'What is wrong today'", "–", "–",
                        f"{label_}: {len(urls)} page(s):\n" + "\n".join(_detail(D, label_, u) for u in urls),
                        SMALL_STEPS.get(label_, "Fix as described."), SMALL_STEPS.get(label_, "Fix as described."), "content",
                        "The issue no longer shows for the page.",
                        crawl_note if label_.startswith(("Updated after", "Google has not")) else f"From {checked(D)}."))
    return out


def cleanups(D):
    """Hand-written rows from data/cleanup-fixes.csv (priority, where, wrong, todo, who, check)."""
    return [_row(r["priority"], "Small clean-ups", r["where"], "–", "–", r["wrong"],
                 re.sub(r"^\d+\.\s*", "", r["todo"].split("\\n")[0]),
                 r["todo"].replace("\\n", "\n"), r["who"], r["check"], "Checked live.")
            for r in _hand_rows(D, "cleanup-fixes.csv")]


def after():
    return [_row("Medium", "After the fixes", "Search Console", "–", "–", "Google needs to see the changes.",
                 "Resubmit the sitemap and request indexing for each changed page; then compare after 4 weeks.",
                 _steps([f"Resubmit the sitemap ({ROOT_SITEMAP}) in Search Console.",
                         "Request indexing for each changed page.",
                         "Re-run all checks and compare Search Console numbers after 4 weeks."]), "content",
                 "Sitemap shows 'Success' with today's date.", "")]


def build(D, pages):
    D.facts = R.page_facts(D)
    rows = (not_indexed(D, pages) + merges(D) + refocus(D) + competitor_sets(D, pages) + dead_redirects(D) +
            internal_links_rows(D) + thin_and_copies(D, pages) + honest_dates(D, pages) + mobile_speed(D) +
            improve(D, pages) + small_fixes(D, pages) + cleanups(D) + after())
    order = []
    for r in rows:
        if r["Fix group"] not in order:
            order.append(r["Fix group"])
    out = []
    for i, r in enumerate(rows, 1):
        r["Fix group"] = f"{order.index(r['Fix group']) + 1}. {r['Fix group']}"
        r.update({"ID": f"F{i:03d}", "Status": "", "Owner": "", "Done date": ""})
        out.append({c: (r[c][:32000] if isinstance(r[c], str) else r[c]) for c in COLS})
    return out
