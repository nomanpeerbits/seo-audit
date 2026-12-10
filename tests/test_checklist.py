"""The Fix checklist never calls a page 'not in Google' without a live check, and its evidence cells say what they show."""
import unittest
from collections import defaultdict
from types import SimpleNamespace

from seo_audit import checklist, workbook_rows as R

URL = "https://www.example.com/blog/a/"
NOT_ON = {"verdict": "URL is not on Google", "coverage": "Page is not indexed: Crawled - currently not indexed",
          "last_crawl": "4 Apr 2026, 07:15:00", "last_crawl_date": "2026-04-04", "crawl_allowed": "Yes",
          "page_fetch": "Successful", "indexing_allowed": "Yes", "inspected_at": "2026-04-09T12:00:00Z"}


def fake(live=None, source="live"):
    D = SimpleNamespace()
    D.pages = {URL: {"words": 900, "title": "A", "h1": "A", "title_len": 1, "meta": "m", "meta_len": 130}}
    D.dates = {URL: {"cluster": "Basics", "published": "2025-11-10", "updated": "2026-03-30"}}
    D.index = {URL: ("Crawled - currently not indexed", "2026-03-24")}
    D.index_source = {URL: source}
    D.live = {URL: live} if live else {}
    D.report_date = "2026-04-03"
    D.metrics = {(URL, "before"): (0, 150, 9.6), (URL, "after"): (0, 240, 9.9)}
    D.wintot, D.queries, D.own_share = {}, {}, {URL: 0.92}
    D.winq = defaultdict(lambda: defaultdict(list))
    D.winq[URL]["before"] = [(90, "notes vs docs", 0, 6.9)]
    D.winq[URL]["after"] = [(35, "notes vs docs", 0, 9.4)]
    D.inlinks = defaultdict(list)
    D.facts = defaultdict(dict)
    D.crawl_day = "9 Apr 2026"
    return D


class NotIndexedRows(unittest.TestCase):
    PAGE = [{"URL": URL, "Our recommendation": "Fix now: not in Google"}]

    def test_row_only_with_live_check(self):
        self.assertEqual(checklist.not_indexed(fake(), self.PAGE), [])          # no live inspection: no row
        rows = checklist.not_indexed(fake(NOT_ON), self.PAGE)
        self.assertEqual(len(rows), 1)
        self.assertIn("Live check 9 Apr 2026", rows[0]["What is wrong today"])
        self.assertIn("Request indexing", rows[0]["What to do (step by step)"])

    def test_indexed_live_means_no_row(self):
        back = dict(NOT_ON, verdict="URL is on Google", coverage="Page is indexed")
        self.assertEqual(checklist.not_indexed(fake(back), self.PAGE), [])

    def test_duplicate_canonical_is_not_called_self_canonical(self):
        other = "https://www.example.com/blog/b/"
        dup = dict(NOT_ON, coverage="Page is not indexed: Duplicate, Google chose different canonical than user",
                   user_canonical=URL, google_canonical=other)
        row = checklist.not_indexed(fake(dup), self.PAGE)[0]
        self.assertNotIn("canonical is itself", row["What is wrong today"])
        self.assertIn(f"Google's choice {other}", row["What is wrong today"])
        self.assertIn("copy of " + other, row["Our recommendation (from the data)"])
        self.assertNotIn("not a technical fault", row["Our recommendation (from the data)"])

    def test_noindex_gets_a_developer_fix(self):
        noidx = dict(NOT_ON, coverage="Page is not indexed: Excluded by 'noindex' tag", indexing_allowed="No: 'noindex' detected")
        row = checklist.not_indexed(fake(noidx), self.PAGE)[0]
        self.assertIn("noindex", row["Our recommendation (from the data)"])
        self.assertEqual(row["Who"], checklist.WHO["dev"])

    def test_self_canonical_says_so(self):
        row = checklist.not_indexed(fake(dict(NOT_ON, user_canonical=URL, google_canonical=URL)), self.PAGE)[0]
        self.assertIn("canonical is itself", row["What is wrong today"])

    def test_evidence_cells(self):
        D = fake(NOT_ON)
        self.assertIn("Before the drop (2 Mar–19 Mar): 0 clicks, 150 views, position 9.6", checklist.numbers(D, URL))
        self.assertIn("• notes vs docs: 90 @ 6.9 → 35 @ 9.4", checklist.searches(D, URL))


class Recommend(unittest.TestCase):
    def test_intended_alternate_is_not_fix_now(self):
        other = "https://www.example.com/blog/b/"
        alt = dict(NOT_ON, coverage="Page is not indexed: Alternate page with proper canonical tag",
                   user_canonical=other, google_canonical=other)
        D = fake(alt)
        D.pages[URL].update(issues=None, img_alt=0, lang="en", h1_count=1)
        D.date_issues = defaultdict(list)
        rec, why, prio = R.recommend(D, URL, {})
        self.assertTrue(rec.startswith("Remove from sitemap"), rec)
        self.assertEqual(prio, "Low")

    def test_report_alone_is_not_fix_now(self):
        D = fake(source="report")
        D.pages[URL].update(issues=None, img_alt=0, lang="en", h1_count=1)
        D.date_issues = defaultdict(list)
        rec, why, prio = R.recommend(D, URL, {})
        self.assertTrue(rec.startswith("Check:"), rec)
        self.assertIn("Not yet confirmed", why)


if __name__ == "__main__":
    unittest.main()
