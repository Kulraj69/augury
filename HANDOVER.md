# State of the build

## Done and working

- Bitemporal SQLite store, append-only forecast ledger with content hashes.
- `snapshot(as_of)` world model; every model reads only through it.
- Ingest: Polymarket (588 resolved + 8 open, with live market prices), FRED
  (six series with per-series release lags), GDELT (volume timelines + article
  lists, 5 s rate limiter, disk cache).
- Model: category base rate (Laplace) with an optional GDELT news tilt.
- Citation validator: uncited or future-dated citations reject the forecast.
- Eval harness: walk-forward at 7 days lead, Brier, log loss, calibration, ECE,
  skill score.
- CLI `python -m augury.cli run`, 15 tests, README and LIMITS with the real
  numbers.

## Measured

504 scored questions, Brier 0.1939 against 0.25 for a coin flip, skill 0.2245,
ECE 0.0892, 20 rejected by the validator. By category: economy 0.1714 (n=292), trade 0.2759 (n=110), geopolitics 0.1655 (n=98), energy 0.3515 (n=3), elections 0.0400 (n=1).

## Blocked on this machine

- GDELT returns HTTP 429 (it rate-limits by address and this one is shared), so
  no news series exists in the current store and the model ran as base rate only.
- FRED graph CSV timed out repeatedly; the connector and its lag logic are
  tested with a fixture, but no FRED rows are in the store.
- Polymarket CLOB price history returns HTTP 410 for resolved markets, so the
  crowd comparison cannot be reconstructed for the backtest. Live prices are
  logged at forecast time instead.

## Next, in order

1. Get GDELT in from a non-shared address, or backfill from a mirror, and turn
   the news component on. Re-score; that is the first real test of whether the
   tilt helps or hurts.
2. Crowd baseline for live questions: grade the 8 logged forecasts when they
   resolve, and widen the open-question pull (the tag filter is narrow).
3. Calibration layer: isotonic on resolved history, tuned only out of sample.
4. Numeric questions: quantile forecasts and CRPS, which needs a TSFM adapter.
5. Divergence detector over GDELT z-scores and market jumps.
6. API and situation-room views last, once the numbers are worth looking at.
