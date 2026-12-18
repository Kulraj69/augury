# augury

An open-source world-forecasting engine. It ingests public data, keeps a
bitemporal store, forecasts real questions with a probability, cites every claim
it makes, and scores itself against what actually happened.

No personal data, no individual predictions, no automated actions in the world.
Read `LIMITS.md` before quoting a number, and read the section below titled
"Reading the report" before quoting one of the bad ones.

---

## 1. What this is, and what it is not

It is a spine: a store with two clocks, a single read path, one honest model, a
citation validator, an append-only ledger, and a scoring harness that runs
before any clever model exists. Every layer above the spine — foundation models,
LLM agents, calibration, divergence detection, simulation, API, dashboard — is
listed at the end as not built.

It is not a forecasting engine yet. In the run committed here the only active
component is a category base rate, and the README says that in the same sentence
as the score rather than below it.

---

## 2. Quickstart

```bash
./run.sh                        # tests, then ingest, forecast, validate, score, log
python3 tests/test_augury.py    # 15 tests, no network, ~0.3 s
```

`run.sh` prints its stages as it goes and writes `out/report.json`. A cold run
takes about 30–60 seconds; everything is cached on disk afterwards, and
`python3 -m augury.cli run --skip-ingest` re-scores from the existing store in
under a second.

Requirements: Python 3.10 or newer, standard library only. No pip install, no
Docker, no API keys.

### The console output of the run committed here

```
ok   test_base_rate_only_counts_resolved_questions
ok   test_bitemporal_snapshot_hides_future
ok   test_brier_and_skill
ok   test_calibration_bins
ok   test_forecast_hash_changes_with_probability
ok   test_forecast_is_deterministic
ok   test_fred_csv_parsing_uses_release_lag
ok   test_ledger_is_append_only
ok   test_polymarket_dates_and_categories
ok   test_polymarket_outcome_parsing
ok   test_snapshot_never_returns_a_future_row
ok   test_validator_accepts_a_cited_forecast
ok   test_validator_rejects_future_citation
ok   test_validator_rejects_uncited_claim
failed: 0
  ingesting: fred, gdelt, polymarket
  fred: 25291 observations
  gdelt timeline conflict: skipped (HTTP Error 429: Too Many Requests)
  gdelt: rate-limited from this address, skipping the rest
  gdelt: 0 observations, 0 documents
  polymarket: 539 resolved, 8 open, 8 market quotes
  store by source: {"fred": 25291, "polymarket_questions": 600}
  DEGRADED: no rows from gdelt; the model runs without those components and the report says so
  ingest took 31.0s
  eval set: 524 questions with a 7-day lead time
{
 "n": 504,
 "brier": 0.1939,
 "brier_coin": 0.25,
 "brier_base_rate_only": 0.1939,
 "skill_vs_coin": 0.2245,
 "ece": 0.0892
}
  live forecasts logged: 8
  report: out/report.json
```

GDELT returned HTTP 429. It rate-limits by client address, and this machine
shares one. The run continues without it, prints `DEGRADED`, and the report
carries `"degraded_sources": ["gdelt"]`. That is the intended behaviour: a
missing source degrades the model visibly rather than silently.

---

## 3. The pipeline, in order, and why it is in that order

```
ingest ──▶ store (two clocks) ──▶ snapshot(as_of) ──▶ forecast ──▶ validate ──▶ ledger ──▶ score
```

1. **Ingest** writes raw public data into the store. Nothing downstream reads a
   network response directly; if a fetch fails, the failure is a row count, not
   an exception in a model.
2. **Store** attaches two timestamps to every row (section 4). This is the only
   place where the passage of time is recorded, so it has to happen at write
   time.
3. **Snapshot** is the only read path models get. It applies the time filter in
   one place, so leakage is a property of one function instead of a property of
   every model author's discipline.
4. **Forecast** computes a probability and, in the same pass, builds a rationale
   whose every claim carries evidence ids it actually used.
5. **Validate** rejects the forecast if any claim is uncited or cites something
   that was not public at `as_of`. Rejection happens before the write, so an
   uncited forecast never exists in the ledger at all.
6. **Ledger** appends the forecast with a content hash.
7. **Score** runs only on questions whose resolution happened after the forecast
   date, and only through a snapshot taken before the resolution.

Scoring is step 7 but it was built first, because a forecasting system with no
scorer cannot tell you whether any later change helped.

---

## 4. The two clocks, and why `snapshot` is the only read path

Every observation carries:

| column | meaning |
|---|---|
| `ts` | when the value was true in the world |
| `published_at` | when a person could first have known it |
| `ingested_at` | when this system actually learned it |
| `backfilled` | 1 when the row was fetched after the fact |

`ts` and `published_at` are not the same number and the gap is where backtests
lie. A monthly CPI reading for October is true on 1 October but published in
mid-November. FRED's `CPIAUCSL` rows here carry a 45-day lag for exactly that
reason; `DCOILWTICO` carries one day. The lag lives in a per-series table in
`augury/ingest/fred.py` and is applied when the row is written, not when it is
read, so a reader cannot forget it.

`snapshot(as_of)` returns a `Ctx` with four readers:

```python
ctx.series("fred:CPIAUCSL")        # values whose published_at <= as_of
ctx.docs()                         # documents whose published_at <= as_of
ctx.market_price(question_id)      # latest quote with ts <= as_of
ctx.resolved(category)             # questions whose resolved_at <= as_of
```

Why one read path matters: the base rate is computed from resolved questions. If
it could see questions that resolved *after* the forecast date, it would be
reading the answer sheet, and the score would look excellent and mean nothing.
`ctx.resolved()` filters on `resolved_at <= as_of`, so at any `as_of` the base
rate is built only from questions that had already finished.

The claim is checked rather than asserted. `test_snapshot_never_returns_a_future_row`
seeds a store with a row published after `as_of` and asserts it is absent from
every reader, and `test_bitemporal_snapshot_hides_future` does the same for a
single series value.

`ingested_at` exists for a different failure: a source that revises history.
Storing it lets a later version refuse rows learned after the snapshot when the
row is a revision rather than a backfill. v0.1 stores it and does not yet branch
on it; that is a gap, not a feature.

---

## 5. How a forecast is produced

One function, `augury/models/forecast.py::forecast(ctx, question)`.

```
base  = (yes + 1) / (n + 2)                      # Laplace-smoothed category base rate
tilt  = clamp(0.12 * log(volume_ratio), ±0.4)    # only when a news series exists
p     = sigmoid(logit(base) + tilt)
```

- `yes` and `n` come from `ctx.resolved(category)`: questions in the same
  category that had resolved before `as_of`. Laplace smoothing keeps a category
  with 3 questions from producing 0.0 or 1.0.
- `volume_ratio` is GDELT coverage of that theme in the 14 days before `as_of`
  divided by its average over the previous 90 days. It is a category-level
  signal, not a question-level one; that is a real limitation.
- `0.12` is hand-set. Fitting it on these questions and then scoring on the same
  questions would be circular, and there is no held-out set here big enough to
  fit it honestly.
- The market price, when one exists, is recorded as a component and is **not**
  used in `p`. That is deliberate for now and is the single biggest weakness in
  the model: the run logs `p = 0.5` next to `market = 0.022` on one question.
  Blending the market in would immediately improve the score and would also make
  the system a mirror of the crowd, which is not what it is for. The next
  version has to earn the blend rather than assume it.

Every forecast records `components`, so a reader can see which parts were live:
the run committed here has `"components_active": ["base_rate"]`.

---

## 6. What the citation validator rejects, and why

A rationale is a list of claims:

```json
{"text": "economy base rate: 118 of 292 questions resolved Yes before 2026-11-30T00:00:00Z",
 "evidence": ["q:pm_0x9a19...", "q:pm_0x7fbc..."]}
```

`augury/validate.py` rejects the whole forecast when:

1. **A claim has no citation.** An unsourced sentence in a rationale is an
   invitation to invent evidence, so it is not allowed to exist in the ledger.
2. **A citation was not public at `as_of`.** Citing a question that resolved
   after the snapshot is leakage with a receipt attached.
3. **The evidence list omits a citation used in a claim.** The forecast's
   top-level `evidence` must be a superset of everything the claims cite, so a
   reader can fetch the full evidence set from one field.
4. **The probability or a component is outside (0, 1).**

Rejections are counted, not swallowed: the committed run rejected 20 of 524
questions, almost all in categories where nothing had resolved before the
snapshot, so there was nothing legitimate to cite.

The validator is the reason this system has no LLM in the loop yet. An LLM would
produce better prose and worse citations, and the rule here is that the citation
comes first.

---

## 7. What the ledger guarantees

- **Append-only per (question, as_of).** `add_forecast` refuses a second write
  for the same pair and returns the existing id, so re-running the pipeline does
  not inflate the record or overwrite yesterday's belief.
- **Content hash.** `Forecast.digest()` is a SHA-256 over question id, `as_of`,
  probability, components, rationale, sorted evidence, model version and
  creation time. Two forecasts that differ anywhere hash differently
  (`test_forecast_hash_changes_with_probability`).
- **What it does not guarantee.** The hash detects edits to a row *only if the
  hash was recorded somewhere else*. In v0.1 it is not: the database owner can
  rewrite a forecast and its hash together. Real tamper-evidence needs the hash
  published out of band — a git commit, a public scorecard, a timestamping
  service. That is a v0.2 item and it is not claimed here.

---

## 8. Reading the report

`out/report.json`, from the committed run:

```json
{"generated_at": "2026-12-18T09:11:19Z", "model": "augury-v0.1.0", "horizon_days": 7,
 "store": {"observations": 25291, "documents": 0, "questions": 600, "forecasts": 942},
 "sources": {"fred": 25291, "polymarket_questions": 600},
 "degraded_sources": ["gdelt"], "components_active": ["base_rate"]}
```

- `store.forecasts` (942) is larger than this run's `eval.n` (504) because the
  ledger accumulates across runs and because live forecasts are stored too. It
  is a count of distinct (question, `as_of`) pairs ever written.
- `documents: 0` is GDELT being blocked. With GDELT working this is the count of
  citable articles.
- `degraded_sources` and `components_active` are the two fields to read before
  reading any score. If `components_active` is `["base_rate"]`, the score is a
  base rate.

```json
"eval": {"n": 504, "rejected": 20,
         "brier": 0.1939, "log_loss": 0.5886, "ece": 0.0892,
         "brier_coin": 0.25, "brier_base_rate_only": 0.1939,
         "skill_vs_coin": 0.2245}
```

- **`brier` 0.1939.** Mean squared error of the probability against the outcome.
  0.25 is a coin flip, 0 is perfect. Lower is better.
- **`brier_coin` 0.25.** The same questions scored with a flat 0.5. The gap
  between this and `brier` is the entire value of the model.
- **`brier_base_rate_only` 0.1939.** Identical to `brier`, and that is the
  honest headline: with no news series, the model *is* the base rate.
- **`skill_vs_coin` 0.2245.** `1 - 0.1939/0.25`. Knowing the category base rate
  removes about 22% of the coin flip's error. That is a real, if modest, number.
- **`log_loss` 0.5886.** Heavily penalises confident mistakes. It is higher than
  it needs to be for a well-calibrated model, which the calibration table
  explains.
- **`ece` 0.0892.** Expected calibration error over 5 bins: on average, the
  stated probability is 8.9 points away from the observed frequency.

The calibration table is where the model looks worst, and it should be read in
full:

| bin | n | mean p | observed |
|---|---|---|---|
| 0.0–0.2 | 137 | 0.142 | **0.365** |
| 0.2–0.4 | 363 | 0.232 | 0.196 |
| 0.4–0.6 | 3 | 0.467 | 0.333 |
| 0.6–0.8 | 1 | 0.667 | 0.000 |

The first row is the problem: questions this model prices around 14% resolve Yes
36.5% of the time, a factor of two and a half. The model is badly
**under**confident in the low range — the Laplace prior pulls thin categories
toward 0.5, and the base rate for a category is a poor guide to the individual
question. The last two rows are noise (n = 3 and n = 1) and should not be read
as findings.

By category:

| category | n | Brier |
|---|---|---|
| economy | 292 | 0.1714 |
| geopolitics | 98 | 0.1655 |
| trade | 110 | **0.2759** |
| energy | 3 | 0.3515 |
| elections | 1 | 0.0400 |

`trade` at 0.2759 is worse than a coin flip, on 110 questions. The base rate for
trade questions is systematically wrong: the category contains many near-duplicate
markets ("tariff above X by date Y" at many thresholds) whose Yes rates are not
interchangeable. That is a real finding about this model and it is left in
rather than smoothed out. `energy` (n=3) and `elections` (n=1) carry no
information.

`live` lists the open questions forecast at `as_of = now`, with the market price
recorded beside the model's probability. These are the forecasts that will
eventually make a crowd comparison possible; eight are logged.

---

## 9. Reproducing the eval

The eval set is built by `cli.eval_set`: every resolved question whose
resolution is at least 8 days in the past, forecast at `resolved_at - 7 days`,
skipped if the question's own deadline had already passed at that point. Each
forecast is computed from a fresh `snapshot(as_of)`, so the base rate for
question *i* is built only from questions that resolved before *i*'s forecast
date. This is a walk-forward test, not a random split.

What would make the eval wrong, in order of likelihood: a source that publishes
a value with a `published_at` earlier than reality (the lag table is an
assumption); a question whose `resolved_at` is wrong (Polymarket's `closedTime`
is missing on some markets, and those are excluded rather than guessed); and a
category assignment made by keyword rather than by a classifier.

---

## 10. What is not built

- **No time-series foundation models.** No Chronos, TimesFM or Moirai. Numeric
  questions are not forecast at all.
- **No LLM forecasting agents.** No frame/retrieve/critic loop, no multi-trial
  averaging. Every rationale is a template over stored numbers, which is why it
  can be fully cited.
- **No learned aggregation or calibration.** No fitted logit-pooling weights, no
  isotonic regression, no conformal intervals. The calibration table above is
  the evidence that this matters.
- **No divergence detector, no simulation engine.**
- **No API and no dashboard.** CLI only.
- **No tamper-evidence beyond the row hash** (section 7).

---

## 11. Layout, tests, licences

```
augury/schema.py      Observation, Document, Question, MarketQuote, Forecast, hashing
augury/store.py       SQLite schema, append-only ledger
augury/world.py       snapshot(as_of) and the Ctx readers
augury/validate.py    the citation rule
augury/ingest/        polymarket.py, fred.py, gdelt.py
augury/models/        base_rate.py, news.py, forecast.py
augury/eval.py        brier, log loss, calibration, ECE, skill
augury/cli.py         python -m augury.cli run
tests/                15 tests, no network
out/report.json       the committed run
HANDOVER.md           what is done, what is blocked, what is next
```

The tests are the specification of the safety properties: the two snapshot
tests and the three validator tests are the ones to read first.

Data: Polymarket Gamma API (public, read-only, no key), FRED graph CSV (public,
no key), GDELT DOC 2.0 (public, rate-limited by address). Code is Apache-2.0.
Raw source data is not redistributed in this repo beyond the cached CSVs and the
SQLite file; check each source's terms before republishing anything.
