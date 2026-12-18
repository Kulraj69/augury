"""Scoring. Lower Brier is better; 0.25 is a coin flip."""
import math
from typing import List, Dict


def brier(pairs: List[tuple]) -> float:
    return sum((p - o) ** 2 for p, o in pairs) / len(pairs) if pairs else float("nan")


def log_loss(pairs: List[tuple]) -> float:
    eps = 1e-12
    return -sum(o * math.log(max(p, eps)) + (1 - o) * math.log(max(1 - p, eps)) for p, o in pairs) / len(pairs)


def skill(score: float, reference: float) -> float:
    """Brier skill score: 1 is perfect, 0 is no better than the reference."""
    return 1 - score / reference if reference else float("nan")


def calibration(pairs: List[tuple], bins: int = 5) -> List[dict]:
    out = []
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        chunk = [(p, o) for p, o in pairs if lo <= p < hi or (i == bins - 1 and p == 1.0)]
        if not chunk:
            continue
        out.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(chunk),
                    "mean_p": round(sum(p for p, _ in chunk) / len(chunk), 4),
                    "observed": round(sum(o for _, o in chunk) / len(chunk), 4)})
    return out


def ece(pairs: List[tuple], bins: int = 5) -> float:
    total = len(pairs)
    return sum(c["n"] / total * abs(c["mean_p"] - c["observed"]) for c in calibration(pairs, bins)) if total else float("nan")
