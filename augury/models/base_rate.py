"""The baseline every clever model has to beat: how often does this kind of
question resolve Yes, counting only questions that had already resolved."""
from typing import Tuple, List


def base_rate(ctx, category: str, alpha: float = 1.0) -> Tuple[float, int, int, List[str]]:
    rows = ctx.resolved(category)
    yes = sum(1 for r in rows if r["outcome"] == 1)
    n = len(rows)
    p = (yes + alpha) / (n + 2 * alpha)          # Laplace, so a thin category is not 0 or 1
    ids = [f"q:{r['id']}" for r in sorted(rows, key=lambda r: r["resolved_at"])[-3:]]
    return p, yes, n, ids
