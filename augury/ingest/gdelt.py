"""GDELT DOC 2.0: news volume timelines and article lists.

GDELT asks for one request every five seconds; the limiter here is the whole
reason this module is shaped the way it is. Everything is cached on disk, so a
re-run costs nothing.
"""
import hashlib, json, os, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from ..schema import Observation, Document, utc

API = "https://api.gdeltproject.org/api/v2/doc/doc"
MIN_GAP_S = 5.0

# one query per theme; a question is mapped to the nearest theme by keyword
THEMES = {
    "conflict":    '(war OR ceasefire OR "military strike" OR invasion OR troops)',
    "elections":   '(election OR "prime minister" OR president OR parliament OR referendum)',
    "economy":     '(inflation OR "central bank" OR recession OR unemployment OR GDP)',
    "energy":      '(oil OR OPEC OR "natural gas" OR pipeline OR refinery)',
    "trade":       '(tariff OR sanctions OR "trade deal" OR exports OR imports)',
    "geopolitics": '(NATO OR China OR Russia OR Ukraine OR Iran OR Israel OR Taiwan)',
}


class Limiter:
    def __init__(self, gap=MIN_GAP_S):
        self.gap = gap
        self.last = 0.0

    def wait(self):
        dt = time.time() - self.last
        if dt < self.gap:
            time.sleep(self.gap - dt)
        self.last = time.time()


def _get(params, cache_dir, tag, limiter, refresh=False):
    os.makedirs(cache_dir, exist_ok=True)
    key = hashlib.sha256((tag + json.dumps(params, sort_keys=True)).encode()).hexdigest()[:16]
    path = os.path.join(cache_dir, f"{tag}_{key}.json")
    if os.path.exists(path) and not refresh:
        return json.load(open(path))
    limiter.wait()
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "augury/0.1 (open research)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = r.read().decode("utf-8", "replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise RuntimeError(f"gdelt returned non-json: {text[:160]!r}")
    json.dump(data, open(path, "w"))
    return data


def timeline(theme, start, end, cache_dir, limiter, refresh=False):
    q = THEMES[theme]
    params = {"query": q, "mode": "timelinevol", "format": "json",
              "startdatetime": start.strftime("%Y%m%d%H%M%S"),
              "enddatetime": end.strftime("%Y%m%d%H%M%S")}
    return _get(params, cache_dir, f"tl_{theme}", limiter, refresh)


def articles(theme, start, end, cache_dir, limiter, refresh=False, maxrecords=75):
    q = THEMES[theme]
    params = {"query": q, "mode": "artlist", "format": "json", "maxrecords": str(maxrecords),
              "startdatetime": start.strftime("%Y%m%d%H%M%S"),
              "enddatetime": end.strftime("%Y%m%d%H%M%S"),
              "sort": "hybridrel"}
    return _get(params, cache_dir, f"art_{theme}", limiter, refresh)


def _parse_gdelt_ts(s):
    # "20261210T131500Z" or "2026-12-10T13:15:00Z"
    s = s.strip()
    if "T" in s and "-" in s:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    return datetime.strptime(s, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def ingest(store, cache_dir, days=180, refresh=False, now=None, artlist_themes=("geopolitics", "economy")):
    now_dt = datetime.now(timezone.utc)
    now = utc(now or now_dt)
    end = now_dt
    start = end - timedelta(days=days)
    limiter = Limiter()
    obs = docs = 0
    blocked = False
    for theme in THEMES:
        if blocked:
            break
        try:
            data = timeline(theme, start, end, cache_dir, limiter, refresh)
        except Exception as e:
            print(f"  gdelt timeline {theme}: skipped ({e})")
            if "429" in str(e) or "non-json" in str(e):
                print("  gdelt: rate-limited from this address, skipping the rest")
                blocked = True
            continue
        for point in (data.get("data") or [{}])[0].get("data", []) if data.get("data") else []:
            ts = _parse_gdelt_ts(point["date"])
            oid = f"obs:gdelt:{theme}:{ts.strftime('%Y%m%dT%H%M')}"
            store.add_observation(Observation(
                id=oid, series_id=f"gdelt:{theme}:volume", ts=utc(ts), value=float(point["value"]),
                published_at=utc(ts), ingested_at=now, source="gdelt", backfilled=1))
            obs += 1
        if theme in artlist_themes:
            try:
                arts = articles(theme, end - timedelta(days=21), end, cache_dir, limiter, refresh)
            except Exception as e:
                print(f"  gdelt articles {theme}: skipped ({e})")
                continue
            for a in arts.get("articles", []):
                url = a.get("url")
                if not url:
                    continue
                ts = _parse_gdelt_ts(a.get("seendate", ""))
                did = "doc:" + hashlib.sha256(url.encode()).hexdigest()[:16]
                store.add_document(Document(
                    id=did, url=url, title=(a.get("title") or "")[:300], published_at=utc(ts),
                    ingested_at=now, source="gdelt", query=theme))
                docs += 1
    store.set_meta("gdelt_themes", len(THEMES))
    return obs, docs
