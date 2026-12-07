<div align="center">

# Divar Price Tracker

**Watches Divar listings, groups them into real products, prices each one against
the market median, and tells you which listings are actually worth buying.**

[![tests](https://img.shields.io/badge/tests-215%20assertions-2ea043?style=flat-square)](#testing)
[![python](https://img.shields.io/badge/python-3.8%2B-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![dependencies](https://img.shields.io/badge/dependencies-none-2ea043?style=flat-square)](#design-constraints)
[![license](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)
[![PRs](https://img.shields.io/badge/PRs-welcome-brightgreen?style=flat-square)](#contributing)

[فارسی](README.fa.md) · [Architecture](docs/ARCHITECTURE.md) · [Changelog](CHANGELOG.md)

</div>

![Dashboard](assets/dashboard.png)

---

## What it does

[Divar](https://divar.ir) is Iran's largest classifieds site — millions of used
listings, no structure, no price history, and a search box that happily mixes an
iPhone 13 with an iPhone 13 Pro Max. [Torob](https://torob.com) is a price
comparison engine for *new* retail stock.

This tool sits between them:

```
  Divar search  ──▶  scrape + store  ──▶  cluster into products  ──▶  price them
                                             (text normalisation)      (median)
                                                                          │
  Torob reference  ────────────────────────────────────────────────────▶ │
                                                                          ▼
                                                          "this listing is 12%
                                                           under market — buy"
```

Three things happen that most scrapers skip:

1. **Listings are grouped into products, not keywords.** `آیفون ۱۳`, `ایفون 13`
   and `iPhone 13 128GB` are the same phone; `iPhone 13 Pro Max` is not. The
   normaliser strips Persian/Arabic digit variants, unifies brand spellings, and
   extracts model, variant, storage and condition as separate fields.
2. **The price basis is the Divar median, not the reference site.** Torob lists
   *new retail* prices; comparing a used phone against a new one inflates the
   apparent profit by roughly double. Torob is used only as a ceiling and a
   cross-check — never as the number the verdict is based on.
3. **It refuses to answer when the sample is too small.** Below a configurable
   threshold of comparable listings, the verdict is `insufficient data`, not a
   guess.

## Quick start

Requires **Python 3.8+**. No pip install, no virtualenv, no requirements file —
everything is standard library.

```bash
git clone https://github.com/sadeghsk1379/divar-price-tracker.git
cd divar-price-tracker
python divar_tracker.py --serve
```

Then open <http://127.0.0.1:8777>.

On Windows you can double-click **`run.bat`** instead; it locates a Python
interpreter itself (py launcher → `python` on PATH → known install paths) and
explains what to do if it finds none.

### Commands

```bash
python divar_tracker.py --serve        # live dashboard + continuous scraping
python divar_tracker.py --once         # one pass, then exit
python divar_tracker.py --analyze      # recompute profit analysis from stored data
python scan.py                         # scrape → cluster → price, one shot
python run_tests.py                    # run the test suite
```

## How it works

```
config.json
    │
    ▼
divar_tracker.py ──▶ SQLite ──▶ autoref.py ──▶ torob_ref.py ──▶ profit.py
                                                                   │
                                                                   ▼
                                                              report.html
```

| Module | Responsibility |
|--------|----------------|
| `divar_tracker.py` | Fetch loop over Divar's JSON API, SQLite storage, HTTP server, dashboard rendering |
| `autoref.py` | Turns listing titles into structured product keys |
| `textmatch.py` | Persian/Arabic normalisation and fuzzy title similarity |
| `torob_ref.py` | Reference-price lookup and caching |
| `pricestats.py` | Median, quantiles, outlier trimming |
| `profit.py` | The verdict engine: basis selection, thresholds, risk |
| `scan.py` | CLI orchestration of the whole pipeline |

Deeper detail, including the failure modes each design choice guards against, is
in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Configuration

Everything lives in `config.json`:

```jsonc
{
  "interval_seconds": 120,        // scrape cadence
  "max_pages": 3,                 // pages per target per pass
  "request_delay_seconds": 1.2,   // politeness delay between requests
  "database": "data/divar.db",
  "targets": [
    {
      "name": "iPhone 13 — Tehran",
      "url": "https://divar.ir/s/tehran/mobile-phones?q=آیفون ۱۳",
      "ref": { /* optional Torob product to cross-check against */ }
    }
  ],
  "analysis": {
    "risk_pct": 8,                // safety margin subtracted from profit
    "threshold_pct": 10,          // minimum margin to call something profitable
    "min_samples": 5              // below this, no verdict
  }
}
```

Add a target by copying a Divar search URL. Nothing else is required.

## Design constraints

These are deliberate, and they explain most of the code:

- **Standard library only.** A tool a non-developer can run by double-clicking
  cannot depend on `pip install` succeeding behind a filtered connection.
- **SQLite, not a server.** Price history for a few thousand listings does not
  need Postgres, and a file is easier to back up.
- **One HTML file.** The dashboard is generated, self-contained and works
  offline. No build step, no CDN, no JavaScript framework.
- **The scrape is polite.** A fixed delay between requests, a bounded page
  count, and no parallel hammering.

## Testing

```bash
python run_tests.py        # 6 modules, 215 assertions, ~1.6 s, fully offline
python run_tests.py -v     # per-module output
```

The tests are regression guards, not demos. They focus on the cases that look
right and are wrong:

- comparing a used listing against a *new* price basis (doubles the profit)
- treating "like new" as "new"
- issuing a verdict from three listings
- reporting a profit when the purchase price is above market

Torob and Divar are never called during tests — the fixtures in
`tests/fixtures/` are captured responses.

## Project structure

```
divar_tracker.py      scraping loop, storage, HTTP server, dashboard
autoref.py            listing title → product key
textmatch.py          Persian normalisation, similarity
torob_ref.py          reference price lookup
pricestats.py         median / quantile / range
profit.py             verdict engine
scan.py               one-shot pipeline CLI
run_tests.py          test entry point
test_*.py             6 test modules
tests/fixtures/       captured API responses
data/                 category + city reference data (checked in)
config.json           your targets and thresholds
run.bat               Windows launcher
verify_report.mjs     renders the dashboard in a headless browser for QA
```

## FAQ

**Does this violate Divar's terms?**
It calls the same JSON endpoints the Divar web app calls (`api.divar.ir/v8/...`),
at a deliberately low rate: one request every 1.2 seconds, three pages per target.
It does not log in, post, message, or bypass any protection. Those endpoints are
undocumented, so treat this as a grey area and read Divar's terms yourself — the
responsibility is yours.

**Why not just use the Torob price?**
Because Torob prices new stock. A used 2022 phone is not worth the new price, and
using it as the basis produces confident, wrong "profit" numbers.

**Why is the verdict sometimes "insufficient data"?**
Because it is. If there are three comparable listings, the median is noise. The
threshold is configurable, but raising it to get an answer is how people lose
money.

**Does it work outside Iran?**
The code does. Divar and Torob do not serve content outside Iran without a proxy;
set `"use_system_proxy": true` if you have one.

## Roadmap

- [ ] Export to CSV / Excel
- [ ] Per-target history charts
- [ ] Telegram notifications on threshold breach
- [ ] Optional Postgres backend for multi-machine setups

## Contributing

Issues and pull requests are welcome — read [CONTRIBUTING.md](CONTRIBUTING.md)
first. The single most useful contribution is a **failing test** for a case where
the verdict engine gets it wrong; those are worth more than features.

## License

[MIT](LICENSE) © Sadegh Sargazi
