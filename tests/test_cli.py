"""The command line from a user's point of view: init, the demo (whole pipeline on a made-up site), and clear errors.
Each test runs the real CLI in a fresh folder, as a separate process, with no network."""
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent


def cli(*args, cwd):
    env = {k: v for k, v in os.environ.items() if k != "SEO_AUDIT_CONFIG"}   # as a user would run it
    env["PYTHONPATH"] = str(ROOT)
    return subprocess.run([sys.executable, "-m", "seo_audit", *args], cwd=cwd, env=env, capture_output=True, text=True,
                          timeout=300)


class CliTests(unittest.TestCase):
    def test_init_writes_settings_for_the_site(self):
        with tempfile.TemporaryDirectory() as d:
            r = cli("init", "--site", "https://www.example.org", cwd=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            cfg = tomllib.loads((Path(d) / "audit.toml").read_text())
            self.assertEqual(cfg["site"]["url"], "https://www.example.org")
            self.assertEqual(cfg["site"]["sitemap"], "https://www.example.org/sitemap.xml")
            self.assertEqual(cfg["gsc"]["property"], "sc-domain:example.org")
            self.assertNotEqual(cli("init", "--site", "example.org", cwd=d).returncode, 0)   # never overwrites

    def test_unedited_settings_stop_with_a_plain_message(self):
        """init leaves drop_date unset on purpose: the next command says what to set instead of guessing a date."""
        with tempfile.TemporaryDirectory() as d:
            cli("init", "--site", "https://www.example.org", cwd=d)
            self.assertNotIn("drop_date", tomllib.loads((Path(d) / "audit.toml").read_text()).get("periods", {}))
            r = cli("summary", cwd=d)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("drop_date is missing", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_url_with_a_path_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "audit.toml").write_text('[site]\nurl = "https://example.org/blog"\n[periods]\ndrop_date = "2026-03-20"\n')
            r = cli("summary", cwd=d)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("address only", r.stderr)

    def test_recent_drop_without_after_window_says_when_to_run(self):
        from datetime import date, timedelta
        with tempfile.TemporaryDirectory() as d:
            drop = date.today() - timedelta(days=5)
            (Path(d) / "audit.toml").write_text(f'[site]\nurl = "https://example.org"\n[periods]\ndrop_date = "{drop}"\n')
            r = cli("build", cwd=d)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("after = [", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_without_settings_it_says_what_to_do(self):
        with tempfile.TemporaryDirectory() as d:
            r = cli("summary", cwd=d)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("seo-audit init", r.stderr)

    def test_demo_builds_a_checked_workbook(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "demo.xlsx"
            r = cli("demo", "--out", str(out), cwd=d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(r.stdout.count("PASS"), 4, r.stdout)
            wb = openpyxl.load_workbook(out, read_only=True)
            self.assertIn("Fix checklist", wb.sheetnames)
            rows = list(wb["Fix checklist"].iter_rows(values_only=True))
            groups = {r[2].split(". ", 1)[1] for r in rows[1:]}
            for g in ("Pages not in Google's index (checked live)", "Merge pages that cover the same topic",
                      "Refocus pages that compete", "Fix internal links", "Honest 'updated' dates"):
                self.assertIn(g, groups)
            text = " ".join(str(c) for ws in wb for row in ws.iter_rows(values_only=True) for c in row if c)
            self.assertNotIn("(to write", text)


if __name__ == "__main__":
    unittest.main()


class PlainErrorTests(unittest.TestCase):
    """Known problems (bad input files, Search Console access, expired sign-in) print one line, never a traceback."""

    def test_subclasses_print_plainly(self):
        from unittest import mock
        from seo_audit import __main__ as cli_main, gsc_api
        for exc in (gsc_api.SignInExpired("Sign-in expired or revoked: delete data/gsc-token.json and run again"),
                    gsc_api.PropertyAccessError(403, "forbidden", "sc-domain:example.org")):
            with mock.patch.object(cli_main, "_main", side_effect=exc):
                with self.assertRaises(SystemExit) as cm:
                    cli_main.main([])
                self.assertIn(str(exc), str(cm.exception.code))

    def test_other_errors_still_raise(self):
        from unittest import mock
        from seo_audit import __main__ as cli_main
        with mock.patch.object(cli_main, "_main", side_effect=KeyError("bug")):
            with self.assertRaises(KeyError):
                cli_main.main([])
