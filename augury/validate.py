"""The rule that keeps rationales honest: no claim without a stored citation.

A rationale is a list of claims:
    {"text": "...", "evidence": ["obs:fred:CPIAUCSL:2026-10-01", "q:pm_1234"]}
A claim with no evidence, or with evidence that was not public at as_of, makes
the whole forecast invalid and it is never written to the ledger.
"""
from typing import List
from .schema import ValidationError, Forecast


def validate_forecast(f: Forecast, ctx) -> None:
    if not (0.0 < f.p < 1.0):
        raise ValidationError(f"probability out of range: {f.p}")
    if not f.rationale:
        raise ValidationError("empty rationale")
    cited = set()
    for i, claim in enumerate(f.rationale):
        if not isinstance(claim, dict) or "text" not in claim or "evidence" not in claim:
            raise ValidationError(f"claim {i} is not {{text, evidence}}")
        ev = claim["evidence"]
        if not ev:
            raise ValidationError(f"claim {i} has no citation: {claim['text'][:80]!r}")
        for e in ev:
            if not ctx.evidence_visible(e):
                raise ValidationError(f"claim {i} cites {e}, which was not public at {ctx.as_of}")
            cited.add(e)
    missing = cited - set(f.evidence)
    if missing:
        raise ValidationError(f"evidence list is missing citations used in claims: {sorted(missing)}")
    if not f.components:
        raise ValidationError("no components")
    for k, v in f.components.items():
        if not (0.0 < v < 1.0):
            raise ValidationError(f"component {k} out of range: {v}")
