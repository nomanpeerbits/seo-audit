"""Small offline checks for: reviewed pairs written with full addresses, column names without a peak period, the thin-page
exemption words, the verify-hosts file with nothing to check, host matching, Windows-safe dates, and the demo's temp folder."""
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from seo_audit import extract, verify
from seo_audit import workbook_rows as W
from seo_audit.live import when
from seo_audit.site import SITE

ROOT = Path(__file__).resolve().parent.parent
PAIR = {"stronger_page": "/blog/a/", "weaker_page": "/blog/b/", "shared_searches": "5", "shared_search_impressions": "100",
        "weaker_share_shared": "0.5", "text_similarity": "0.2", "suggestion": "WATCH", "stronger_avg_pos_on_shared": "4.0",
        "weaker_avg_pos_on_shared": "9.0", "top_shared_searches": "x"}
WHY = "why (read: titles, H1, H2 outline, shared searches)"


class ReviewedPairTests(unittest.TestCase):
    def kinds(self, keep, other, action="MERGE (301 other -> keep)"):
        D = mock.Mock(pairs=[PAIR], reviewed=W.reviewed_index([{"keep_page": keep, "other_page": other,
                                                               "reviewed_action": action, WHY: "same topic"}]))
        return [(r["Type"], r["Read by hand"]) for r in W.competing(D)]

    def test_paths_and_full_urls_find_the_same_reviewed_pair(self):
        for keep, other in (("/blog/a/", "/blog/b/"), (SITE + "/blog/a/", SITE + "/blog/b/"), (SITE + "/blog/a/", "/blog/b/")):
            self.assertEqual(self.kinds(keep, other), [("Merge", "Yes")], (keep, other))

    def test_reviewed_in_the_other_order_and_keep_both(self):
        self.assertEqual(self.kinds(SITE + "/blog/b/", SITE + "/blog/a/", "DIFFERENTIATE"), [("Keep both, refocus", "Yes")])

    def test_unreviewed_pair_stays_a_small_overlap(self):
        D = mock.Mock(pairs=[PAIR], reviewed={})
        self.assertEqual([(r["Type"], r["Read by hand"]) for r in W.competing(D)], [("Small overlap", "No")])


class NotInGoogleTests(unittest.TestCase):
    URL = SITE + "/blog/x/"

    def rec(self, status, live=None):
        D = mock.Mock(index={self.URL: (status, None)}, dates={}, metrics={}, report_date="9 Apr 2026", date_issues={},
                      live={self.URL: live} if live else {})
        with mock.patch.object(W, "small_issues", return_value=[]), mock.patch.object(W, "is_article", return_value=False):
            return W.recommend(D, self.URL, {})[::2]       # (recommendation, priority)

    def test_live_verdict_decides_whatever_the_coverage_text(self):
        for coverage in ("Excluded by 'noindex' tag", "Blocked by robots.txt", "Soft 404", "Not found (404)", "Page with redirect",
                         "Duplicate without user-selected canonical", "Alternate page with proper canonical tag",
                         "Crawled - currently not indexed", "Discovered - currently not indexed", "Something new Google invents", ""):
            live = {"verdict": "URL is not on Google", "coverage": coverage}
            self.assertEqual(self.rec(coverage, live), ("Fix now: not in Google", "High"), coverage)
        self.assertEqual(self.rec("URL is unknown to Google", {"verdict": "URL is unknown to Google", "coverage": ""}),
                         ("Fix now: not in Google", "High"))

    def test_live_says_indexed_beats_an_old_report(self):
        live = {"verdict": "URL is on Google", "coverage": "Submitted and indexed"}
        self.assertNotEqual(self.rec("Crawled - currently not indexed", live)[0], "Fix now: not in Google")
        self.assertNotIn("Check", self.rec("Crawled - currently not indexed", live)[0])

    def test_report_only_is_a_check_for_every_not_indexed_kind(self):
        for status in ("Excluded by 'noindex' tag", "Blocked by robots.txt", "Soft 404", "Not found (404)", "Page with redirect",
                       "Duplicate without user-selected canonical", "Alternate page with proper canonical tag",
                       "Crawled \u2013 currently not indexed", "Discovered - currently not indexed", "URL is unknown to Google",
                       "Blocked due to access forbidden (403)", "Server error (5xx)"):
            self.assertEqual(self.rec(status), ("Check: Google's report says not indexed", "Medium"), status)

    def test_indexed_statuses_are_not_flagged(self):
        for status in ("Indexed", "Indexed, though blocked by robots.txt", "Submitted and indexed", ""):
            self.assertNotIn("not indexed", self.rec(status)[0], status)
            self.assertFalse(W._report_says_not_indexed(status), status)

    def test_reason_matches_the_coverage(self):
        self.assertIn("noindex", W._not_in_google_why("Excluded by 'noindex' tag"))
        self.assertIn("robots.txt", W._not_in_google_why("Blocked by robots.txt"))
        self.assertIn("Something new", W._not_in_google_why("Something new"))


class ColumnAndThinTests(unittest.TestCase):
    def test_period_count_follows_the_periods_present(self):
        d = (date(2026, 1, 1), date(2026, 1, 2))
        self.assertEqual(W.periods_label({"before": d, "after": d, "queries": d}), "2 periods")
        self.assertEqual(W.periods_label({"before": d, "after": d, "peak": d, "last_year": d, "queries": d}), "4 periods")
        self.assertEqual(W.periods_label({"after": d}), "1 period")

    def test_thin_exemption_matches_words_in_any_case(self):
        for name in ("Legal page", "legal", "Privacy policy", "Terms and conditions", "Blog category", "Product Categories",
                     "Tag page", "Author page", "Authors", "Contact us"):
            self.assertTrue(W.THIN_EXEMPT_WORDS.search(name), name)
        for name in ("Blog article", "Help article", "Product or site page", "Documentation", "Comparison page"):
            self.assertFalse(W.THIN_EXEMPT_WORDS.search(name), name)


class HostTests(unittest.TestCase):
    def links(self, *hrefs):
        html = "<html lang='en'><body>" + "".join(f"<a href='{h}'>x</a>" for h in hrefs) + "</body></html>"
        f, *_ = extract.extract(SITE + "/blog/x/", html, {}, 200, None)
        return f["internal_links"], f["external_links"]

    def test_lookalike_domain_is_external(self):
        self.assertEqual(self.links("https://notexample.com/a"), (0, 1))
        self.assertEqual(self.links("https://example.com.evil.org/a"), (0, 1))

    def test_own_domain_and_subdomains_are_internal(self):
        self.assertEqual(self.links("https://example.com/a", "https://www.example.com/b", "https://docs.example.com/c",
                                    "https://EXAMPLE.com:8080/d", "/e"), (5, 0))

    def test_verify_only_trusts_the_real_domain(self):
        self.assertTrue(verify._on_site("https://www.example.com/a"))
        self.assertTrue(verify._on_site("http://example.com/a"))
        self.assertFalse(verify._on_site("https://notexample.com/a"))
        self.assertFalse(verify._on_site("https://example.org/example.com"))


class VerifyHostsEmptyTests(unittest.TestCase):
    def test_nothing_to_check_writes_a_header_and_does_not_crash(self):
        logs = []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(verify, "candidate_urls", return_value={}):
            rows, path = verify.verify_hosts(mock.Mock(), Path(d), log=logs.append)
            self.assertEqual(rows, [])
            self.assertEqual(path.read_text().strip(), ",".join(verify.HOST_FIELDS))
        self.assertTrue(any("nothing to check" in m for m in logs))


class DateFormatTests(unittest.TestCase):
    def test_day_has_no_padding_and_no_platform_specific_format(self):
        self.assertEqual(when({"inspected_at": "2026-04-09T10:00:00Z"}), "9 Apr 2026")
        self.assertEqual(when({"inspected_at": "2026-04-19T10:00:00Z"}), "19 Apr 2026")
        self.assertEqual(when({"inspected_at": "bad"}), "")


class DemoTempFolderTests(unittest.TestCase):
    def test_demo_removes_its_working_folder(self):
        with tempfile.TemporaryDirectory() as scratch, tempfile.TemporaryDirectory() as work:
            env = {k: v for k, v in os.environ.items() if k != "SEO_AUDIT_CONFIG"}
            env.update(PYTHONPATH=str(ROOT), TMPDIR=scratch, TEMP=scratch, TMP=scratch)
            r = subprocess.run([sys.executable, "-m", "seo_audit", "demo", "--out", "d.xlsx"], cwd=work, env=env,
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("Working folder", r.stdout)
            self.assertEqual(os.listdir(scratch), [])


if __name__ == "__main__":
    unittest.main()
