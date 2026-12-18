"""FRED series, fetched as CSV. No API key needed for the graph endpoint.

The release lag matters more than the number: a monthly CPI reading is not
public on the first of the month it describes. Each series carries its own lag,
and `published_at` is the observation date plus that lag, so a snapshot taken
before publication cannot see it.
"""
import csv, io, os, urllib.request
from datetime import datetime, timedelta, timezone
from ..schema import Observation, utc

BASE = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"

SERIES = {
    "CPIAUCSL": ("inflation", 45),      # CPI, monthly, published mid-following-month
    "UNRATE":   ("unemployment", 25),
    "FEDFUNDS": ("policy_rate", 35),
    "DCOILWTICO": ("oil", 1),           # daily
    "GDPC1":    ("gdp", 90),
    "T10Y2Y":   ("yield_curve", 1),
}


def fetch_series(sid, cache_dir, refresh=False):
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, f"{sid}.csv")
    if os.path.exists(path) and not refresh:
        return open(path).read()
    req = urllib.request.Request(BASE.format(sid=sid), headers={"User-Agent": "augury/0.1"})
    last = None
    for _ in range(2):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                text = r.read().decode("utf-8", "replace")
            open(path, "w").write(text)
            return text
        except Exception as e:      # fred is slow from some networks; retry once
            last = e
    raise RuntimeError(f"fred {sid} unavailable: {last}")


def ingest(store, cache_dir, refresh=False, now=None, series=None):
    now = utc(now or datetime.now(timezone.utc))
    n = 0
    chosen = {k: v for k, v in SERIES.items() if (series is None or k in series)}
    for sid, (theme, lag_days) in chosen.items():
        try:
            text = fetch_series(sid, cache_dir, refresh)
        except Exception as e:
            print(f"  fred {sid}: skipped ({e})")
            continue
        for row in csv.DictReader(io.StringIO(text)):
            raw = (row.get(sid) or row.get("VALUE") or "").strip()
            if not raw or raw == ".":
                continue
            try:
                value = float(raw)
                d = datetime.fromisoformat(row["observation_date"]).replace(tzinfo=timezone.utc)
            except (ValueError, KeyError):
                continue
            published = d + timedelta(days=lag_days)
            oid = f"obs:fred:{sid}:{d.date().isoformat()}"
            store.add_observation(Observation(
                id=oid, series_id=f"fred:{sid}", ts=utc(d), value=value,
                published_at=utc(published), ingested_at=now, source="fred",
                vintage=f"lag{lag_days}d", backfilled=1))
            n += 1
    store.set_meta("fred_series", len(SERIES))
    return n
