"""A small, honest news feature: is coverage of this theme unusually loud?

It is a category-level signal, not a per-question one. That is a real
limitation and it is written into the README rather than hidden.
"""
from datetime import timedelta
from typing import Tuple, List, Optional
from ..schema import parse


def volume_ratio(ctx, theme: str, recent_days: int = 14, baseline_days: int = 90) -> Tuple[Optional[float], int, int, List[str]]:
    series = ctx.series(f"gdelt:{theme}:volume", limit=2000)
    if not series:
        return None, 0, 0, []
    end = parse(ctx.as_of)
    recent_start = end - timedelta(days=recent_days)
    base_start = recent_start - timedelta(days=baseline_days)
    recent = [v for ts, v in series if parse(ts) > recent_start]
    base = [v for ts, v in series if base_start <= parse(ts) <= recent_start]
    if not recent or not base:
        return None, len(recent), len(base), []
    rm = sum(recent) / len(recent)
    bm = sum(base) / len(base)
    if bm <= 0:
        return None, len(recent), len(base), []
    ids = ctx.observation_ids(f"gdelt:{theme}:volume", limit=3)
    return rm / bm, len(recent), len(base), ids
