# Contributing

Thanks for helping. Bug reports, fixes and new checks are all welcome.

## Set up

```bash
git clone https://github.com/spcaeo/seo-audit-workbook && cd seo-audit-workbook
make setup          # pip install -e ".[gsc]" and run the tests
make demo           # a sample workbook from a made-up site
```

## Rules

- **Tests never touch the network or a real site.** They run against the made-up site in `tests/audit.test.toml`. Mock HTTP
  (see `tests/test_gsc_api.py`) and build data in a temporary folder.
- **No real site data in the repository.** Fixtures are hand-written pages on example.com, made-up numbers, made-up names.
  Never commit a `data/` folder, a database, a workbook built from a real site, or credentials.
- **Every number in the workbook comes from collected data.** A new check reads the database or a file in `data/`, and its
  row says where the number came from (the Notes column).
- **Keep the wording plain.** Rows are read by content writers and developers, not only SEO people. Say what is wrong, what
  to do and how to check it, in short sentences.
- **Site-specific values go in `audit.toml`** (`seo_audit/site.py` reads it), never in the code.
- Run `python3 -m unittest discover -s tests -t .` before opening a pull request. CI runs the same tests, plus the demo,
  on Python 3.11–3.13.

## Adding a check

1. Collect or derive the data in its own module, store it in the database or a CSV in `data/`.
2. Add the row builder in `checklist.py` (a fix group) or a column in `workbook_rows.py`.
3. If it can be wrong in a way a reader can't see, add a check to `verify_workbook.py`.
4. Add it to the demo data in `demo.py` so the sample workbook shows it, and a test.
