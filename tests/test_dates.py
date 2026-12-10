import unittest
from datetime import date

from seo_audit.dates import page_issues, to_date


def row(**kw):
    base = {"published": date(2025, 1, 10), "updated": date(2025, 1, 10), "shown_on_page": None,
            "sitemap_lastmod": None, "title": "Note-taking basics", "google_status": "Indexed",
            "google_last_crawled": date(2026, 11, 30)}
    base.update(kw)
    return base


def codes(r, bulk=None):
    return {c for c, _, _ in page_issues(r, date(2026, 12, 2), bulk or {}, True)}


class DateTests(unittest.TestCase):
    def test_to_date(self):
        self.assertEqual(to_date("2025-09-23T10:25:34+00:00"), date(2025, 9, 23))
        self.assertEqual(to_date("September 23, 2025"), date(2025, 9, 23))
        self.assertIsNone(to_date("soon"))

    def test_stale_and_old_year(self):
        self.assertIn("not_updated_12m", codes(row()))
        self.assertIn("old_year_in_title", codes(row(title="Best note apps 2025")))
        self.assertNotIn("old_year_in_title", codes(row(title="Best note apps 2026")))

    def test_google_side(self):
        r = row(updated=date(2026, 11, 24), google_last_crawled=date(2026, 9, 1))
        self.assertTrue({"update_not_seen_by_google", "not_crawled_60d"} <= codes(r))
        self.assertIn("not_indexed", codes(row(google_status="Crawled - currently not indexed")))

    def test_mismatch_and_bulk(self):
        r = row(updated=date(2026, 11, 16), shown_on_page=date(2026, 11, 1), sitemap_lastmod=date(2026, 11, 2))
        c = codes(r, {date(2026, 11, 16): 14})
        self.assertTrue({"shown_date_mismatch", "sitemap_date_mismatch", "bulk_update_day"} <= c)
