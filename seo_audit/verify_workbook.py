"""Read the finished workbook back and check it against the data, before anyone sends it.

    python3 -m seo_audit verify-workbook --out "<path>.xlsx"

Checks (each prints PASS or FAIL with the rows involved):
  1. Every 'Pages not in Google's index' row is a page the live URL Inspection called 'URL is not on Google'.
  2. No page the live inspection found in Google is called 'Fix now: not in Google' anywhere (All pages, checklist).
  3. The 'after the drop' views in the checklist match Search Console's own total for that page, read separately from
     the page's report (gsc_page_window). The page pull adds jump links (#section) to the page, so the checklist may be
     higher; it must never be lower. It fails when no row could be compared although those totals exist (the labels
     no longer match the data), and when the data was pulled for other dates than the settings now say.
  4. Every checklist row has a recommendation and steps.
"""
import re

import openpyxl

from .live import inspected, is_indexed
from .site import PERIODS, label


def run(conn, path, log=print):
    wb = openpyxl.load_workbook(path, read_only=True)
    live = inspected(conn)
    rows = list(wb["Fix checklist"].iter_rows(values_only=True))
    h = {k: i for i, k in enumerate(rows[0])}
    pages = list(wb["All pages"].iter_rows(values_only=True))
    ph = {k: i for i, k in enumerate(pages[0])}
    fails = []

    g1 = [r for r in rows[1:] if "Pages not in Google's index" in r[h["Fix group"]]]
    bad = [r[h["ID"]] for r in g1 if r[h["Page / where"]] not in live or is_indexed(live[r[h["Page / where"]]]["verdict"])]
    fails += [f"1: {i} is not confirmed 'not on Google' by a live check" for i in bad]
    log(f"{'PASS' if not bad else 'FAIL'}  1. {len(g1)} not-indexed rows, all confirmed live")

    wrong = [p[ph["URL"]] for p in pages[1:] if p[ph["Our recommendation"]] == "Fix now: not in Google"
             and p[ph["URL"]] in live and is_indexed(live[p[ph["URL"]]]["verdict"])]
    fails += [f"2: {u} is in Google (live) but marked 'Fix now: not in Google'" for u in wrong]
    log(f"{'PASS' if not wrong else 'FAIL'}  2. no page found in Google is marked 'not in Google'")

    try:
        tot = {(u, p): i for u, p, i in conn.execute(
            "SELECT url, period, impressions FROM gsc_page_window WHERE exact = 1")}
    except Exception:              # no live checks loaded yet
        tot = {}
    n = low = candidates = 0
    for r in rows[1:]:
        where, nums = r[h["Page / where"]] or "", r[h["Google numbers"]] or ""
        if where in {u for u, _ in tot}:
            candidates += 1
        m = re.search(re.escape(label("after")) + r": \d[\d,]* clicks?, ([\d,]+) views", nums)
        if not m or not where.startswith("http") or " " in where:
            continue
        own = tot.get((where, "after"))
        if own is None:
            continue
        n += 1
        if int(m.group(1).replace(",", "")) < own:
            low += 1
            fails.append(f"3: {r[h['ID']]} shows {m.group(1)} views after the drop; the page's own report says {own:,}")
    if tot and candidates and not n:
        low += 1
        fails.append("3: no checklist row could be compared with Search Console's page totals: the window labels do not "
                     "match the data. Run 'seo-audit gsc-pull' again, then 'seo-audit build'.")
    try:
        pulled = {(s_, e_) for s_, e_ in conn.execute(
            "SELECT DISTINCT start_date, end_date FROM gsc_page_metrics WHERE period = 'after'")}
    except Exception:
        pulled = set()
    want = (PERIODS["after"][0].isoformat(), PERIODS["after"][1].isoformat())
    if pulled and want not in pulled:
        low += 1
        fails.append(f"3: the data was pulled for {sorted(pulled)} but the settings say after = {list(want)}. Run "
                     "'seo-audit gsc-pull' again.")
    log(f"{'PASS' if not low else 'FAIL'}  3. after-drop views match Search Console's page report ({n} rows compared)")

    empty = [r[h["ID"]] for r in rows[1:] if not r[h["Our recommendation (from the data)"]] or not r[h["What to do (step by step)"]]]
    fails += [f"4: {i} has no recommendation or steps" for i in empty]
    log(f"{'PASS' if not empty else 'FAIL'}  4. every row has a recommendation and steps ({len(rows) - 1} rows)")
    for f in fails[:40]:
        log("   " + f)
    return fails
