"""Duplicate-content and keyword-cannibalisation rules (no network)."""
import unittest

from seo_audit.overlap import cannibal_pairs, cannibal_queries, duplicate_pairs, same_field

TEMPLATE = " ".join(f"template word{i}" for i in range(60))


def page(topic, n=80):
    return TEMPLATE + " " + " ".join(f"{topic} detail{i} about {topic}" for i in range(n))


class DuplicateTests(unittest.TestCase):
    def test_shared_template_is_not_duplication_but_copied_body_is(self):
        texts = {f"u{i}": page(f"topic{i}") for i in range(10)}
        texts["copy"] = page("topic3")                      # same body as u3
        pairs, own = duplicate_pairs(texts)
        self.assertEqual([(p["page_a"], p["page_b"]) for p in pairs], [("copy", "u3")])
        self.assertLess(own["copy"], 0.05)                  # nothing of its own
        self.assertGreater(own["u5"], 0.5)

    def test_same_title(self):
        rows = [{"url": "a", "title": "Shop"}, {"url": "b", "title": "shop "}, {"url": "c", "title": "Other"}]
        self.assertEqual(same_field(rows, "title"), {"shop": ["a", "b"]})


class CannibalTests(unittest.TestCase):
    def test_two_pages_sharing_a_query(self):
        rows = [dict(url="a", query="shopify vs wix", impressions=60, clicks=0, position=9),
                dict(url="b", query="shopify vs wix", impressions=40, clicks=0, position=14),
                dict(url="c", query="shopify vs wix", impressions=2, clicks=0, position=50),   # too small a share
                dict(url="a", query="rare", impressions=5, clicks=0, position=3),
                dict(url="b", query="rare", impressions=5, clicks=0, position=4)]              # query too small
        c = cannibal_queries(rows)
        self.assertEqual([x["query"] for x in c], ["shopify vs wix"])
        self.assertEqual([r["url"] for r in c[0]["pages"]], ["a", "b"])
        p = cannibal_pairs(c)
        self.assertEqual((p[0]["page_a"], p[0]["page_b"], p[0]["shared_queries"]), ("a", "b", 1))


if __name__ == "__main__":
    unittest.main()
