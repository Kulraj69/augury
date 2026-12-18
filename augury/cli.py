"""One command: python -m augury.cli run

ingest -> build the eval set from already-resolved questions -> forecast each one
through a point-in-time snapshot -> validate every citation -> score -> forecast
the open questions for later grading -> write out/report.json.
"""
import argparse, json, os, sys, time
from datetime import datetime, timedelta, timezone

from .store import Store
from .world import snapshot
from .schema import utc, parse
from .validate import validate_forecast
from .models.forecast import forecast
from .models.base_rate import base_rate
from . import eval as ev
from .ingest import fred as fred_ing, gdelt as gdelt_ing, polymarket as pm_ing

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "out")


def source_counts(store):
    out = {}
    for r in store.db.execute("SELECT source, count(*) c FROM observations GROUP BY source"):
        out[r["source"]] = out.get(r["source"], 0) + r["c"]
    for r in store.db.execute("SELECT source, count(*) c FROM documents GROUP BY source"):
        out[r["source"] + "_docs"] = r["c"]
    for r in store.db.execute("SELECT source, count(*) c FROM questions GROUP BY source"):
        out[r["source"] + "_questions"] = r["c"]
    return out


def do_ingest(store, refresh=False, themes=None, days=110):
    t0 = time.time()
    print("  ingesting: fred, gdelt, polymarket", flush=True)
    n_fred = fred_ing.ingest(store, os.path.join(DATA, "fred"), refresh=refresh)
    print(f"  fred: {n_fred} observations", flush=True)
    if themes:
        gdelt_ing.THEMES = {k: v for k, v in gdelt_ing.THEMES.items() if k in themes}
    o, d = gdelt_ing.ingest(store, os.path.join(DATA, "gdelt"), days=days, refresh=refresh)
    print(f"  gdelt: {o} observations, {d} documents", flush=True)
    r, op, q = pm_ing.ingest(store)
    print(f"  polymarket: {r} resolved, {op} open, {q} market quotes", flush=True)
    counts = source_counts(store)
    print(f"  store by source: {json.dumps(counts, sort_keys=True)}", flush=True)
    degraded = [s for s in ("fred", "gdelt") if not counts.get(s)]
    if degraded:
        print(f"  DEGRADED: no rows from {', '.join(degraded)}; "
              f"the model runs without those components and the report says so", flush=True)
    print(f"  ingest took {time.time() - t0:.1f}s", flush=True)
    return counts, degraded


def eval_set(store, now, horizon_days=7, min_age_days=8):
    """Resolved questions old enough to forecast `horizon_days` before they resolved."""
    rows = store.db.execute(
        "SELECT * FROM questions WHERE outcome IS NOT NULL AND resolved_at IS NOT NULL "
        "ORDER BY resolved_at").fetchall()
    out = []
    for r in rows:
        q = dict(r)
        resolved = parse(q["resolved_at"])
        as_of = resolved - timedelta(days=horizon_days)
        if as_of < now - timedelta(days=400) or resolved > now - timedelta(days=min_age_days):
            continue
        if parse(q["resolves_on"]) < as_of:
            continue
        out.append((q, utc(as_of)))
    return out


def run(args):
    os.makedirs(OUT, exist_ok=True)
    store = Store(os.path.join(DATA, "augury.db"))
    now = datetime.now(timezone.utc)
    counts, degraded = ({}, [])
    if not args.skip_ingest:
        counts, degraded = do_ingest(store, refresh=args.refresh, themes=args.themes)
    else:
        counts = source_counts(store)
        degraded = [s for s in ("fred", "gdelt") if not counts.get(s)]

    items = eval_set(store, now, horizon_days=args.horizon)
    print(f"  eval set: {len(items)} questions with a {args.horizon}-day lead time")
    scored, rejected, by_cat = [], 0, {}
    for q, as_of in items:
        ctx = snapshot(store, as_of)
        f = forecast(ctx, q)
        if f is None:
            rejected += 1
            continue
        try:
            validate_forecast(f, ctx)
        except Exception as e:
            rejected += 1
            print(f"  rejected {q['id']}: {e}")
            continue
        store.add_forecast(f)
        scored.append((q, f))

    pairs = [(f.p, q["outcome"]) for q, f in scored]
    base_pairs = [(f.components["base_rate"], q["outcome"]) for q, f in scored]
    market_pairs = [(f.components["market"], q["outcome"]) for q, f in scored if "market" in f.components]
    coin = [(0.5, q["outcome"]) for q, f in scored]

    for q, f in scored:
        by_cat.setdefault(q["category"], []).append((f.p, q["outcome"]))

    report = {
        "generated_at": utc(now),
        "model": "augury-v0.1.0",
        "horizon_days": args.horizon,
        "store": {"observations": store.count("observations"), "documents": store.count("documents"),
                  "questions": store.count("questions"), "forecasts": store.count("forecasts")},
        "sources": counts,
        "degraded_sources": degraded,
        "components_active": sorted({k for q, f in scored for k in f.components}),
        "eval": {
            "n": len(pairs), "rejected": rejected,
            "brier": round(ev.brier(pairs), 4) if pairs else None,
            "log_loss": round(ev.log_loss(pairs), 4) if pairs else None,
            "ece": round(ev.ece(pairs), 4) if pairs else None,
            "brier_coin": round(ev.brier(coin), 4) if coin else None,
            "brier_base_rate_only": round(ev.brier(base_pairs), 4) if base_pairs else None,
            "skill_vs_coin": round(ev.skill(ev.brier(pairs), ev.brier(coin)), 4) if pairs else None,
            "calibration": ev.calibration(pairs) if pairs else [],
            "by_category": {k: {"n": len(v), "brier": round(ev.brier(v), 4)} for k, v in
                            sorted(by_cat.items(), key=lambda kv: -len(kv[1]))},
        },
    }
    if market_pairs:
        report["eval"]["n_with_market"] = len(market_pairs)
        report["eval"]["brier_market"] = round(ev.brier(market_pairs), 4)

    # live forecasts: log now, grade later
    live = []
    ctx_now = snapshot(store, now)
    for q in ctx_now.open_questions():
        f = forecast(ctx_now, q)
        if f is None:
            continue
        try:
            validate_forecast(f, ctx_now)
        except Exception:
            continue
        store.add_forecast(f)
        live.append({"question": q["text"], "category": q["category"], "resolves_on": q["resolves_on"],
                     "p": f.p, "components": f.components, "market": f.components.get("market"),
                     "hash": f.hash})
    report["live_logged"] = len(live)
    report["live"] = sorted(live, key=lambda r: r["resolves_on"])[:20]

    json.dump(report, open(os.path.join(OUT, "report.json"), "w"), indent=1)
    print(json.dumps({k: report["eval"][k] for k in
                      ("n", "brier", "brier_coin", "brier_base_rate_only", "skill_vs_coin", "ece")}, indent=1))
    print(f"  live forecasts logged: {report['live_logged']}")
    print(f"  report: {os.path.join(OUT, 'report.json')}")
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(prog="augury")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="ingest, forecast, score, log live questions")
    r.add_argument("--horizon", type=int, default=7, help="days of lead time in the backtest")
    r.add_argument("--skip-ingest", action="store_true")
    r.add_argument("--refresh", action="store_true")
    r.add_argument("--themes", nargs="*", default=None, help="restrict GDELT themes")
    a = ap.parse_args(argv)
    if a.cmd in (None, "run"):
        run(a if a.cmd else ap.parse_args(["run"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
