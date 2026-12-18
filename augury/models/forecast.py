"""One model, two components, every number cited.

p = sigmoid(logit(base_rate) + 0.12 * log(volume_ratio))

The 0.12 is a hand-set coefficient, not a fitted one. Fitting it on the same
questions we then score would be the exact kind of self-deception the blueprint
warns about, and v0.1 has no held-out set big enough to fit it honestly.
"""
import math
from typing import Optional
from ..schema import Forecast
from . import base_rate as br
from . import news as nw

MODEL_VERSION = "augury-v0.1.0"
NEWS_COEF = 0.12


def _logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def _sigmoid(x):
    return 1 / (1 + math.exp(-x))


def forecast(ctx, question: dict) -> Optional[Forecast]:
    cat = question["category"]
    base, yes, n, qids = br.base_rate(ctx, cat)
    ratio, n_recent, n_base, obs_ids = nw.volume_ratio(ctx, cat)

    claims = []
    if qids:
        claims.append({
            "text": f"{cat} base rate: {yes} of {n} questions in this category resolved Yes before {ctx.as_of}",
            "evidence": qids})
    else:
        claims.append({
            "text": f"no {cat} questions had resolved before {ctx.as_of}; using the Laplace prior of 0.5",
            "evidence": [f"q:{question['id']}"] if ctx.evidence_visible(f"q:{question['id']}") else qids or []})
        if not claims[-1]["evidence"]:
            return None    # nothing to cite, so nothing gets written

    tilt = 0.0
    if ratio is not None and obs_ids:
        tilt = max(-0.4, min(0.4, NEWS_COEF * math.log(ratio)))
        claims.append({
            "text": f"news volume for {cat} in the {n_recent} windows before {ctx.as_of} was "
                    f"{ratio:.2f}x its prior average over {n_base} windows",
            "evidence": obs_ids})

    p = _sigmoid(_logit(base) + tilt)
    components = {"base_rate": round(base, 6)}
    if ratio is not None:
        components["news"] = round(_sigmoid(_logit(base) + tilt), 6)

    market = ctx.market_price(question["id"])
    if market is not None:
        components["market"] = round(market, 6)

    evidence = sorted({e for c in claims for e in c["evidence"]})
    return Forecast(question_id=question["id"], as_of=ctx.as_of, p=round(p, 6),
                    components=components, rationale=claims, evidence=evidence,
                    model_version=MODEL_VERSION)
