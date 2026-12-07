# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] — 2026-12-07

First public release. The tool had been running privately against live Divar
listings; this is the cleaned-up, documented, tested version.

### Added

- Scraping loop with configurable cadence, page depth and politeness delay.
- SQLite price history — every listing snapshot is kept, not just the latest.
- Product clustering: listing titles are normalised (Persian/Arabic digit and
  letter variants, ZWNJ, brand spellings) and split into model, variant, storage
  and condition before being grouped.
- Reference-price lookup against Torob, used as a ceiling and a cross-check.
- Verdict engine with a configurable risk margin, minimum profit threshold and a
  minimum sample size below which it returns `insufficient data` instead of a
  guess.
- Self-contained HTML dashboard: no build step, no CDN, no framework, works
  offline. Live mode polls the local server; file mode refreshes itself.
- Single-instance guard on the dashboard port, with automatic port advance when
  a different program holds it.
- `run.bat` that locates a Python interpreter on Windows without requiring it on
  `PATH`.
- 215 assertions across six test modules, fully offline, with captured API
  fixtures.
- GitHub Actions CI across Python 3.8–3.13 plus linting.

### Security

- Listing titles are attacker-controlled text and end up inside a `<script>`
  element in the generated dashboard. The JSON payload is now escaped
  (`<`, `>`, `&`, U+2028, U+2029 → `\uXXXX`) so a title containing `</script>`
  cannot terminate the block early. Covered by `test_render.py`.

### Fixed

- Comparing a used listing against a new-retail reference price, which roughly
  doubled the apparent profit.
- Treating "در حد نو" (like new) as new when selecting a price basis.
- Emitting a profit verdict when the purchase price was already above the market
  median.
- Two instances binding the same port on Windows, both writing to the same
  database and corrupting the price history.

[Unreleased]: https://github.com/sadeghsk1379/divar-price-tracker/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/sadeghsk1379/divar-price-tracker/releases/tag/v1.0.0
