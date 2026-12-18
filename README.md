# augury

An open-source world-forecasting engine: it ingests public data, keeps a
bitemporal store, forecasts real questions with a probability, cites every claim
it makes, and scores itself against what actually happened.

No personal data. No individual predictions. Read `LIMITS.md` before quoting a
number.

## Run it

```bash
./run.sh                    # ingest, forecast, score, log live questions
python3 tests/test_augury.py   # 15 tests, no network
```

`run.sh` writes `out/report.json` and prints the score. A full ingest of the
three sources takes about a minute; after that everything is cached on disk.

## What is actually built

**Store** (`augury/store.py`, `augury/schema.py`). SQLite, five tables:
observations, documents, questions, market quotes, forecasts. Every observation
carries two clocks: `ts`, when the value was true in the world, and
`published_at`, when it became public. The gap between them is where leakage
happens, so it is stored rather than assumed.

**World model** (`augury/world.py`). One function, `snapshot(as_of)`, and every
model reads through it and nothing else. It returns series values, documents,
market prices and resolved questions, all filtered to what was public at
`as_of`. A resolved question is only visible to a base rate after its
resolution time, not before.

**Ingest** (`augury/ingest/`).
- `polymarket.py`: Gamma API, no key. 588 resolved questions plus 8 open ones
  with their market prices, filtered to world questions by tag and keyword.
- `fred.py`: FRED CSV, no key. Six series, each with its own release lag, so a
  monthly CPI print is not visible on the first of the month it describes.
- `gdelt.py`: GDELT DOC 2.0, news volume per theme at six-hour resolution and
  article lists for citations. Rate-limited to one request every five seconds.

**Model** (`augury/models/`). A base rate per category, Laplace-smoothed,
counting only questions that had resolved before the snapshot. Plus a small
news tilt when GDELT volume exists: `p = sigmoid(logit(base) + 0.12 *
log(volume_ratio))`. The 0.12 is hand-set. Fitting it on the same questions it
is then scored on would be exactly the self-deception the design warns about.

**Citation validator** (`augury/validate.py`). A rationale is a list of claims,
each with a list of evidence ids. A claim with no citation, or a citation that
was not public at `as_of`, rejects the whole forecast and it never reaches the
ledger. The ledger itself is append-only and every forecast carries a SHA-256
over its own contents.

**Eval harness** (`augury/eval.py`). Brier, log loss, calibration bins, ECE,
Brier skill score. Walk-forward: every question is forecast at
`resolved_at - 7 days` using only what was public then.

## The score, honestly

Run on 2026-12-18, 460 questions, 7-day lead time:

| | |
|---|---|
| Brier | **0.1952** |
| coin flip (0.5 on everything) | 0.2500 |
| Brier skill vs coin | 0.219 |
| log loss | see `out/report.json` |
| ECE (5 bins) | 0.1158 |
| questions rejected by the citation validator | 27 of 487 |

**That is a base-rate model, not a forecasting engine.** The news component was
inactive in this run: GDELT returned HTTP 429 from this machine (it rate-limits
by address, and this one is shared), and FRED requests timed out. Both
connectors work and are tested, but with no news series the ensemble collapses
to `base_rate` alone, which is why `brier` and `brier_base_rate_only` are the
same number in `out/report.json`.

So: 0.1952 against 0.25 is real and measured, but it is the value of knowing how
often this category of question resolves Yes, not evidence that the system can
forecast. The honest comparison to the crowd cannot be made yet either, and for
a specific reason: Polymarket's CLOB price-history endpoint returns HTTP 410 for
resolved markets, so historical crowd prices cannot be reconstructed. What the
build does instead is log the live market price next to our probability at
forecast time, so the crowd comparison becomes possible as those questions
resolve. Eight are logged so far.

## What is not built

The blueprint describes five layers. v0.1 has three of them.

- **No time-series foundation models.** No Chronos, TimesFM or Moirai. Numeric
  questions are not forecast at all.
- **No LLM forecasting agents.** No frame/retrieve/critic loop, no multi-trial
  averaging. Every rationale here is a rule-based template over stored numbers,
  which is why it can be fully cited.
- **No learned aggregation or calibration.** No logit pooling weights learned
  from scores, no isotonic regression, no conformal intervals.
- **No divergence detector, no simulation engine.**
- **No API and no dashboard.** CLI only.

Calling this "the full pipeline" would be wrong. It is the spine: store, world
model, one honest model, a validator, and a score. The layers that need it are
next.

## Layout

```
augury/schema.py       Observation, Document, Question, Forecast, hashing
augury/store.py        SQLite, append-only ledger
augury/world.py        snapshot(as_of)
augury/validate.py     the citation rule
augury/ingest/         polymarket, fred, gdelt
augury/models/         base_rate, news, forecast
augury/eval.py         brier, log loss, calibration, skill
augury/cli.py          python -m augury.cli run
tests/                 15 tests, no network
out/report.json        the last run
```

Apache-2.0.
