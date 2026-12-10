# Security

## What the tool touches

- Search Console: read-only scope (`webmasters.readonly`). It never submits sitemaps, requests indexing or changes settings.
- Credentials: a service-account or OAuth client file you point it at. An OAuth token is saved in the site's `data/`
  folder with file mode 600. Never commit `data/` or credential files (`.gitignore` covers the usual names).
- The audited site: normal page requests, a few at a time.

## Reporting a problem

Please do not open a public issue for a security problem. Use GitHub's private vulnerability reporting
("Security" tab → "Report a vulnerability") on this repository. We aim to reply within a week.
