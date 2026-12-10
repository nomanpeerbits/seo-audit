"""The client workbook: why traffic fell, what to fix, where, how, and a checklist to track it.

    python3 -m seo_audit workbook --out "<path>.xlsx"

Built only from verified data (database + data/*.csv written by the other commands). Sheets: Read me, Why traffic
fell, Daily around the drop, Topic groups, Action plan, Fix checklist, All pages, Redirects, Competing pages, Competing searches,
Duplicate content, Internal links, Address checks, Other URLs in Google, Google AI answers.
"""
from collections import defaultdict

from . import site as S
from . import workbook_rows as R

STATUS = '"To do,In progress,Done,Not needed"'
PERIODS = [(p, S.NAMES[p], S.span(p)) for p in ("last_year", "peak", "before", "after") if p in S.PERIODS]
DROP_DAY = S.fmt_day(S.DROP_DATE)


# ---------------------------------------------------------------- traffic sheets

def why_traffic_fell(D):
    months = D.conn.execute("""SELECT substr(day,1,7), SUM(clicks), SUM(impressions),
                                      ROUND(SUM(position*impressions)/SUM(impressions),1), COUNT(*)
                               FROM gsc_daily WHERE country='all' GROUP BY 1""").fetchall()
    if not months:
        return []
    note = {S.DROP_DATE.strftime("%Y-%m"): f"Drop starts {DROP_DAY}"}
    best = max(months, key=lambda r: (r[1] or 0) / max(r[4], 1))[0]       # most clicks per day
    note[best] = (note.get(best, "") + "; " if best in note else "") + "Best month (clicks per day)"
    rows = [{"Month": m, "Days with data": n, "Clicks": c, "Times shown": i, "Average position": p, "Note": note.get(m, "")}
            for m, c, i, p, n in months]
    last_day = D.conn.execute("SELECT MAX(day) FROM gsc_daily WHERE country='all'").fetchone()[0]
    if rows[0]["Days with data"] < 28:
        rows[0]["Note"] = rows[0]["Note"] or "Partial month (Search Console keeps 16 months)"
    if rows[-1]["Days with data"] < 28:
        rows[-1]["Note"] = (rows[-1]["Note"] + "; " if rows[-1]["Note"] else "") + f"Partial month (data up to {last_day})"
    return rows


def daily_around_drop(D):
    rows = D.conn.execute("""SELECT day, clicks, impressions, ROUND(position,1) FROM gsc_daily
                             WHERE country='all' AND day >= ? ORDER BY day""", (S.DAILY_FROM.isoformat(),)).fetchall()
    fc = S.FOCUS_COUNTRY.lower()
    focus = {d: (c, i) for d, c, i in D.conn.execute(
        "SELECT day, clicks, impressions FROM gsc_daily WHERE country=? AND day >= ?", (fc, S.DAILY_FROM.isoformat()))} if fc else {}
    out = []
    for d, c, i, p in rows:
        r = {"Day": d, "Clicks": c, "Times shown": i, "Average position": p}
        if focus:                                           # [gsc] focus_country: the same numbers for one country
            r[f"Clicks ({fc.upper()})"], r[f"Times shown ({fc.upper()})"] = focus.get(d, (None, None))
        r["Note"] = "Drop starts" if d == S.DROP_DATE.isoformat() else ""
        out.append(r)
    return out


def topic_groups(D):
    by = defaultdict(lambda: defaultdict(lambda: [0, 0, 0.0]))
    count = defaultdict(int)
    for url, dt in D.dates.items():
        g = dt.get("cluster") or "Other"
        count[g] += 1
        for per, _, _ in PERIODS:
            c, i, pos = D.metrics.get((url, per), (0, 0, None))
            a = by[g][per]
            a[0] += c or 0
            a[1] += i or 0
            a[2] += (pos or 0) * (i or 0)
    rows = []
    for g, d in by.items():
        r = {"Topic group": g, "Pages": count[g]}
        for per, label, _ in PERIODS:
            c, i, w = d[per]
            r[f"Clicks: {label}"], r[f"Times shown: {label}"], r[f"Position: {label}"] = c, i, round(w / i, 1) if i else None
        a, b = d["before"][0], d["after"][0]
        r["Clicks change, before → after the drop"] = f"{(b - a) / a:+.0%}" if a else ""
        pa, pb = r["Position: Before the drop"], r["Position: After the drop"]
        r["What it means"] = (f"Average position went from {pa} to {pb}" if pa and pb else "")
        if any(R.short(u) == "/" and (D.dates.get(u) or {}).get("cluster") == g for u in D.dates):
            r["What it means"] += f". Includes the home page, which people find by searching '{S.NAME}'"
        rows.append(r)
    rows.sort(key=lambda r: -(r["Times shown: Before the drop"] or 0))
    return rows


def ai_answers(D):
    try:
        rows = D.conn.execute("""SELECT substr(day,1,7), SUM(clicks), SUM(impressions) FROM gsc_genai_daily GROUP BY 1""").fetchall()
    except Exception:          # no file loaded: the table does not exist yet
        rows = []
    allm = {m: (c, i) for m, c, i in D.conn.execute(
        "SELECT substr(day,1,7), SUM(clicks), SUM(impressions) FROM gsc_daily WHERE country='all' GROUP BY 1")}
    out = []
    for m, c, i in rows:
        ac, ai = allm.get(m, (0, 0))
        out.append({"Month": m, "Times shown in Google AI answers": i, "Clicks from AI answers": c,
                    "Share of all times shown": f"{i / ai:.0%}" if ai else "",
                    "Click rate in AI answers": f"{c / i:.2%}" if i else "",
                    "Click rate everywhere else": f"{(ac - c) / (ai - i):.2%}" if ai and ai > i else "",
                    "Note": ""})
    if not out:
        out.append({"Month": "not pulled yet", "Times shown in Google AI answers": None, "Clicks from AI answers": None,
                    "Share of all times shown": "", "Click rate in AI answers": "", "Click rate everywhere else": "",
                    "Note": ("Search Console's AI answers numbers have no API. Save them by hand as data/gsc/genai-report-<date>.json "
                             "(docs/data-files.md) and rebuild. Nothing in the fix list depends on it.")})
    return out


# ---------------------------------------------------------------- fix checklist (see checklist.py)

def copies_summary(D):
    """The .md / .txt copies of every page, from the outside-sitemap check (live) and Search Console."""
    rows = [r for r in D.outside if r["kind"] in (".md copy", ".txt copy")]
    st = defaultdict(int)
    for r in rows:
        st[(r["kind"], r["google_index_status"] or "not reported")] += 1
    shown = sum(int(r["impressions_5windows"] or 0) for r in rows)
    live200 = sum(1 for r in rows if r["final_status"] == "200")
    noidx = sum(1 for r in rows if "noindex" in (r["x_robots_tag"] or "").lower())
    return rows, st, shown, live200, noidx


def action_plan(check):
    groups = defaultdict(list)
    for r in check:
        groups[r["Fix group"]].append(r)
    # (when, minutes per checklist row, why). Effort = rows x minutes, so it grows with the site; None = ongoing work.
    plan = {
        "Pages not in Google's index (checked live)": ("Week 1–2", 60, "A page that is not indexed cannot rank at all."),
        "Merge pages that cover the same topic": ("Week 2–3", 240, "Two weak pages on one topic rank worse than one strong page."),
        "Refocus pages that compete": ("Week 2–4", 180, "Google cannot tell which page to show, so both rank lower."),
        "Competitor page sets": ("Week 2–4", 480, "Several pages on the same comparison split the same searches."),
        "Redirect dead addresses": ("Week 1", 15, "Addresses Google still shows lead to 'page not found'; their value is lost."),
        "Fix internal links": ("Week 1", 30, "Broken and forwarding links waste Google's visits and annoy visitors."),
        "Thin and template pages": ("Week 3–4", 240, "Very short or look-alike pages look low-effort to Google."),
        "Honest 'updated' dates": ("Week 1 (rule), then ongoing", 30, "Dates that move without real changes are a trust signal Google checks."),
        "Mobile page speed": ("Month 1", 960, "Mobile pages slower than Google's 'good' line hold the site back."),
        "Improve pages that lost ranking": ("Month 1–2", None, "Pages that lost rank in the drop need to be the best answer again."),
        "Small page fixes": ("Month 1", 20, "Titles cut off in results, missing descriptions, crawl dates."),
        "Small clean-ups": ("Month 1", 30, "Minor technical tidy-ups."),
        "After the fixes": ("After each step", 15, "Google needs to see the changes before rankings move."),
    }

    def effort(minutes, n):
        if minutes is None:
            return f"Ongoing (about half a day per page, {n} pages)"
        t = minutes * n
        h = round(t / 60)
        total = (f"{t} minutes" if t < 60 else f"about {h} hour{'s' if h > 1 else ''}" if t < 12 * 60
                 else f"about {round(t / 480)} days")
        return total + (f" ({minutes} min per row)" if n > 1 and minutes < 90 else
                        f" ({minutes // 60} h per row)" if n > 1 else "")

    rows = []
    for g, rs in sorted(groups.items(), key=lambda x: int(x[0].split(".")[0])):  # numbered in checklist order
        when, minutes, why = plan.get(g.split(". ", 1)[1], ("", 30, ""))
        prio = min((r["Priority"] for r in rs), key=["High", "Medium", "Low"].index)
        rows.append({"Fix group": g, "Priority": prio, "Rows in Fix checklist": len(rs),
                     "IDs": f"{rs[0]['ID']}–{rs[-1]['ID']}" if len(rs) > 1 else rs[0]["ID"],
                     "Why it matters": why, "Who": ", ".join(sorted({r['Who'] for r in rs})), "When": when,
                     "Effort": effort(minutes, len(rs)), "Status": "", "Owner": "", "Notes": ""})
    return rows


# ---------------------------------------------------------------- read me

def readme(counts):
    c = counts
    return [
        [S.TITLE],
        [""],
        ["In short", c["in_short"]],
        ["What we did", f"We read all {c['pages']} pages in the sitemap, pulled Google Search Console data for {c['months']} months, "
                        + (f"checked {c['addresses']:,} addresses live (following every redirect), " if c["addresses"] else "")
                        + (f"checked {c['links']:,} internal links, " if c["links"] else "")
                        + "and compared every page's text and searches with every other page. Every row comes from that data"
                        + ("; pages involved in merges and competing pairs were also read by hand." if c["read_by_hand"] else ".")],
        [""],
        ["HOW TO USE THIS WORKBOOK"],
        ["Step 1", "Read 'Why traffic fell', 'Daily around the drop' and 'Topic groups' (5 minutes): what happened and where."],
        ["Step 2", f"Open 'Action plan': {c['groups']} groups of fixes in the order we suggest, who does each, and how long it takes."],
        ["Step 3", f"Work through 'Fix checklist': {c['checks']} rows, one action each, with step-by-step instructions. "
                   f"Start with the {c['high']} High rows. Use the Status column (To do / In progress / Done / Not needed), Owner and Done date."],
        ["Step 4", "Use 'All pages' to see any page: our recommendation and why (columns A–B), its Google numbers, dates, index "
                   "status and the small issues on it. Filter column A to see, for example, every page to merge."],
        ["Step 5", "Give 'Redirects' to the developer: every 301 to add, from → to."],
        ["Step 6", "When a group is done, re-run the checks and compare Search Console after 4 weeks."],
        [""],
        ["WHAT EACH TAB MEANS"],
        ["Why traffic fell", f"Clicks, times shown and average position for every month Search Console keeps ({c['first_day']} – {c['last_day']})."],
        ["Daily around the drop", f"Every day from {S.fmt_day(S.DAILY_FROM)} on, so the day the drop started ({DROP_DAY}) is clear."],
        ["Topic groups", f"The site's {c['topics']} topic groups: clicks, times shown and position in each period: "
                         + "; ".join(f"{name} ({sp})" for _, name, sp in PERIODS) + "."],
        ["Action plan", "The fix groups: priority, why it matters, who, when, effort, and which checklist rows belong to it."],
        ["Fix checklist", "Every action, one per row, with its own evidence: the page's Google numbers ("
                          + ", ".join(S.NAMES[p].lower() for p in ("peak", "before", "after") if p in S.PERIODS)
                          + "), the searches it shows for, what is wrong, our recommendation worked out from that data, "
                          "the steps, who, how to check, and notes on where each number came from. No need to open other tabs."],
        ["All pages", f"All {c['pages']} sitemap pages, one row each. Our recommendation: " + "; ".join(f"{k} ({v})" for k, v in c["recs"].items()) + "."],
        ["Redirects", f"{c['redirects']} permanent (301) redirects to add: dead addresses and merged pages."],
        ["Competing pages", f"{c['pairs']:,} pairs of our pages that Google shows for the same searches. 'Merge' and 'Keep both, refocus' "
                            "rows need action; 'Small overlap' rows are for reference. 'Read by hand' = we read both pages."],
        ["Competing searches", f"{c['searches']:,} searches where two or more of our pages each get a real share of Google's views."],
        ["Duplicate content", f"{c['dups']} page pairs whose own text (menus and footer left out) is partly the same."],
        ["Internal links", f"{c['bad_links']} links inside the site that go to a dead page or to an address that forwards, and what to change them to."],
        ["Address checks", f"All {c['addresses']:,} addresses we checked live (www, http, other forms, what Google reported), what each does today."
                           if c["addresses"] else "Not run for this workbook (seo-audit verify-hosts)."],
        ["Other URLs in Google", f"{c['other']:,} addresses Google knows that are not in the sitemap (old addresses, "
                                 "other subdomains): what each does today and what to do." if c["other"] else
                                 "None found, or not run for this workbook (seo-audit outside)."],
        ["Google AI answers", "How often the site appeared in Google's AI answers each month, and the click rate there vs elsewhere."],
        [""],
        ["WORDS USED"],
        ["Times shown", "How many times a page appeared in Google results (Google calls this 'impressions')."],
        ["Position", "Where the page appeared in Google's results, on average. 1 is the top; 11–20 is page 2."],
        ["301 redirect", "A permanent forward: the old address sends visitors and Google to the new one, and the ranking moves with it."],
        ["Index", "Google's list of pages it can show. A page not in the index cannot rank."],
        ["noindex", "A tag or header that tells Google: do not put this address in your index. People and AI tools can still open it."],
        ["Jump link", "A link to one section of a page (the part after #). Google shows these under a result; we add their numbers to the page."],
        ["LCP", "Largest Contentful Paint: how long until the biggest thing on the screen appears. Google's 'good' line is 2.5 seconds."],
        [""],
        ["DATA", c["data_note"]],
    ] + ([["Prepared by", S.PREPARED_BY]] if S.PREPARED_BY else [])


# ---------------------------------------------------------------- writing

URLCOLS = {"URL", "Page A", "Page B", "Page A (keep / main)", "On this page", "Link points to", "Change the link to",
           "Old address (redirect from)", "New address (redirect to)", "Address checked", "Final address",
           "Address Google showed", "Forwards to"}


def _sheet(wb, title, rows, widths=None, wrap=True, status=False, freeze="B2", first_bold=True):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    ws = wb.create_sheet(title)
    if not rows:
        ws.append(["Nothing found"])
        return ws
    cols = list(rows[0])
    ws.append(cols)
    for r in rows:
        ws.append([r[c] for c in cols])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, str) and cell.value[:1] in ("=", "+", "-", "@"):
                cell.data_type = "s"
            cell.alignment = Alignment(vertical="top", wrap_text=wrap)
            if cols[cell.column - 1] in URLCOLS and isinstance(cell.value, str) and cell.value.startswith("http"):
                cell.hyperlink, cell.font = cell.value, Font(color="1F4E9E", underline="single")
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0B1F3A")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 32
    ws.freeze_panes, ws.auto_filter.ref = freeze, ws.dimensions
    for i, c in enumerate(cols, 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = (widths or {}).get(c, 16)
    if first_bold:
        colour = {"High": "F8D7D3", "Medium": "F9EEDA", "Low": "E7F1FB"}
        pcol = cols.index("Priority") + 1 if "Priority" in cols else None
        for r in ws.iter_rows(min_row=2):
            r[0].font = Font(bold=True)
            if pcol and r[pcol - 1].value in colour:
                r[pcol - 1].fill = PatternFill("solid", fgColor=colour[r[pcol - 1].value])
    if status and "Status" in cols:
        letter = ws.cell(row=1, column=cols.index("Status") + 1).column_letter
        dv = DataValidation(type="list", formula1=STATUS, allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{letter}2:{letter}{len(rows) + 1}")
        for r in ws.iter_rows(min_row=2, min_col=cols.index("Status") + 1, max_col=len(cols)):
            for cell in r:
                cell.fill = PatternFill("solid", fgColor="E7F1FB")
    return ws


def build(conn, data_dir, out_path, log=print):
    import openpyxl
    from openpyxl.styles import Alignment, Font
    D = R.Data(conn, data_dir)
    pages = R.all_pages(D)
    from .checklist import build as build_checklist
    check = build_checklist(D, pages)
    plan = action_plan(check)
    redir, comp, srch = R.redirects(D), R.competing(D), R.competing_searches(D)
    dups, links, addr, other = R.duplicates(D), R.internal_links(D), R.address_checks(D), R.other_urls(D)
    topics = topic_groups(D)
    recs = defaultdict(int)
    for p in pages:
        recs[p["Our recommendation"]] += 1
    counts = {"pages": len(pages), "addresses": len(addr), "links": conn.execute("SELECT COUNT(*) FROM page_links").fetchone()[0],
              "groups": len(plan), "checks": len(check), "high": sum(r["Priority"] == "High" for r in check),
              "topics": len(topics), "recs": dict(sorted(recs.items(), key=lambda x: -x[1])), "redirects": len(redir),
              "pairs": len(comp), "searches": len(srch), "dups": len(dups), "bad_links": len(links), "other": len(other)}
    import json
    txt = json.loads((data_dir / "readme-text.json").read_text()) if (data_dir / "readme-text.json").exists() else {}
    span_ = conn.execute("SELECT MIN(day), MAX(day), COUNT(*) FROM gsc_daily WHERE country='all'").fetchone()
    counts.update(first_day=span_[0] or "–", last_day=span_[1] or "–", months=round((span_[2] or 0) / 30.44),
                  read_by_hand=bool(D.reviewed))
    counts["in_short"] = txt.get("in_short", "(to write: add data/readme-text.json, see docs/data-files.md)")
    counts["data_note"] = txt.get("data_note", "Search Console (web search, all countries), the site's own sitemap and pages, "
                                                "and live checks of every address and link, all gathered for this workbook.")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Read me"
    for r in readme(counts):
        ws.append(r)
    ws["A1"].font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 24, 120
    for row in ws.iter_rows(min_row=2):
        row[0].font = Font(bold=True)
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    U = 48
    _sheet(wb, "Why traffic fell", why_traffic_fell(D), {"Note": 60}, first_bold=False)
    _sheet(wb, "Daily around the drop", daily_around_drop(D), {"Note": 30}, first_bold=False)
    _sheet(wb, "Topic groups", topics, {"Topic group": 40, "What it means": 45})
    _sheet(wb, "Action plan", plan, {"Fix group": 42, "Why it matters": 60, "Who": 30}, status=True)
    _sheet(wb, "Fix checklist", check, {"Fix group": 26, "Page / where": 40, "Google numbers": 46,
                                         "Searches it shows for (before → after)": 60, "What is wrong today": 55,
                                         "Our recommendation (from the data)": 60, "What to do (step by step)": 65, "Who": 20,
                                         "How to check it is done": 35, "Notes": 50}, status=True, freeze="E2")
    _sheet(wb, "All pages", pages, {"Our recommendation": 24, "Why": 60, "URL": U, "Topic group": 26, "Title": 45, "H1": 40,
                                    "Meta description": 50, "Issues on this page": 50, "Competes with (same searches)": 50,
                                    "Text same as": 35, R.MAIN_SEARCH: 30, "Google index status": 22, "Author": 22},
           status=True, freeze="E2")
    _sheet(wb, "Redirects", redir, {"Old address (redirect from)": U, "New address (redirect to)": U, "Why": 60}, status=True)
    _sheet(wb, "Competing pages", comp, {"What we found": 55, "What to do": 55, "Our note (pages read by hand)": 55,
                                         "Page A (keep / main)": U, "Page B": U, "Examples (search: views, position of stronger page vs weaker page)": 70})
    _sheet(wb, "Competing searches", srch, {"Search": 40, "Pages (times shown, position)": 70, "What it means": 45})
    _sheet(wb, "Duplicate content", dups, {"Type": 26, "What we found": 45, "What to do": 60, "Page A": U, "Page B": U})
    _sheet(wb, "Internal links", links, {"On this page": U, "Link text": 30, "Link points to": U, "Change the link to": U,
                                         "Where on the page": 30, "Why": 45, "Problem": 28}, status=True)
    _sheet(wb, "Address checks", addr, {"What happens today": 48, "Address checked": U, "Why we checked it": 35,
                                        "Forwards to": U, "Final address": U}, wrap=False)
    _sheet(wb, "Other URLs in Google", other, {"What happens today": 50, "What to do": 50, "Address Google showed": U})
    _sheet(wb, "Google AI answers", ai_answers(D), {"Note": 40}, first_bold=False)
    wb.save(out_path)
    log(f"workbook: {out_path}\n  " + ", ".join(f"{k}={v}" for k, v in counts.items() if k in ("pages", "checks", "high", "groups", "redirects"))
        + f"\n  {counts['recs']}")
    return counts
