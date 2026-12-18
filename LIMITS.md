# Limits

## The number in the README is a base rate

0.1939 Brier against 0.25 is what you get from knowing how often a category of
question resolves Yes. It is not evidence that this system forecasts anything.
With GDELT rate-limited and FRED timing out on the machine that produced the
run, the news component was inactive and the model was `base_rate` alone. The
report says so: `brier` equals `brier_base_rate_only`.

## No crowd comparison yet

The design says score against the market. It cannot be done retrospectively
here: Polymarket's CLOB price-history endpoint returns HTTP 410 for resolved
markets, so there is no historical crowd price to score against. Live prices are
captured at forecast time and stored, which is the only honest route: the
comparison arrives when those questions resolve, not before.

## Selection effects in the eval set

The 504 scored questions are Polymarket questions that (a) matched a
keyword or tag filter, (b) carried a parsed Yes/No outcome, and (c) had a
`resolved_at` at least 8 days in the past. Markets that closed early without a
`closedTime` are excluded from replay, because their true resolution time is
unknown and pretending otherwise would be leakage. That exclusion is not random:
it removes exactly the markets whose resolution date was uncertain.

## Categories are keyword-matched

A question is assigned a category by keyword. "Will the Fed cut rates" is
economy. "Exact Score: Koper 0-3 Maribor" is not, and is filtered out, but the
filter is a word list, not a classifier. Category base rates inherit those
mistakes.

## The 0.12 coefficient is a choice

The news tilt coefficient was set by hand and not fitted. Any weight fitted on
these questions and then scored on the same questions would be circular. There
is no held-out set big enough in this store to fit it properly.

## 27 questions were rejected

The citation validator refused 20 of 524 forecasts, mostly questions in
categories where nothing had resolved before the snapshot, so there was nothing
to cite. Those are not scored. Rejecting them is the intended behaviour, but it
does mean the scored set is slightly easier than the full set.

## What this cannot do

- It does not forecast numeric questions at all.
- It has no LLM in the loop, so it cannot read an article, only count them.
- It cannot tell you why a category's base rate is what it is.
- It has no calibration layer, so its probabilities are not yet trustworthy at
  the extremes; ECE 0.0892 says exactly that, and the 0.0-0.2 calibration bin is the worst of it.
