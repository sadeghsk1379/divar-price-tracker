# Contributing

Thanks for considering it. This project has one rule that matters more than the rest:

> **A failing test for a wrong verdict is worth more than any feature.**

The code that decides "buy this" is the only part where being wrong costs someone
money. Everything else is plumbing.

## The most useful contributions

1. **A test that reproduces a wrong verdict.** Open an issue with the listing
   titles, the prices, and what the tool said versus what it should have said.
   If you can, add it to `test_profit.py` as a failing case.
2. **A product-key bug.** A phone model that gets merged with a different model,
   or split from itself. `autoref.py` has the mapping table; the test file shows
   the expected shape.
3. **A Persian normalisation gap.** Arabic `ي`/`ك` versus Persian `ی`/`ک`, ZWNJ
   handling, digit variants, mixed Latin/Persian titles.
4. **Documentation fixes** — especially where the docs assume knowledge a
   newcomer does not have.

## Development setup

No dependencies, no virtualenv required.

```bash
git clone https://github.com/sadeghsk1379/divar-price-tracker.git
cd divar-price-tracker
python run_tests.py
```

Optional, for linting and pre-commit hooks:

```bash
pip install -e ".[dev]"
pre-commit install
```

## Before you open a pull request

- [ ] `python run_tests.py` passes — all modules, not just yours
- [ ] New behaviour has a test that fails without your change
- [ ] No new third-party dependency (see below)
- [ ] No network calls in tests — use a fixture in `tests/fixtures/`
- [ ] Commit messages describe *why*, not *what*

## House rules

**Standard library only.** The tool has to run on a machine where `pip install`
may not work. If you need a library, open an issue and argue for it first.

**Tests never touch the network.** Capture the response once, put it in
`tests/fixtures/`, replay it. A test that fails because Divar changed its HTML is
not a useful test.

**Scraping stays polite.** Do not raise the default request rate, do not add
parallel workers against Divar, do not add retry storms. The default delay is a
feature.

**Persian in tests, English in code.** Test names and assertions are written in
Persian because that is the language of the problem domain. Code comments and
commit messages are English.

## Reporting a bug

Use the issue template. The three things that make a bug report actionable:

1. What you expected
2. What happened instead
3. The smallest config that reproduces it — a target URL plus thresholds is
   usually enough

## Code of conduct

Participation is covered by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
