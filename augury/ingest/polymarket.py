"""Polymarket Gamma API: resolved questions for the eval, open ones for the ledger.

Read-only. No keys, no wallet, no orders: this module has no code path that can
place a trade, by design.
"""
import json, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
from ..schema import Question, MarketQuote, utc

GAMMA = "https://gamma-api.polymarket.com/markets"

CATEGORY_WORDS = {
    "conflict": ["war", "ceasefire", "military", "invasion", "strike", "missile", "troops", "attack"],
    "elections": ["election", "president", "senate", "parliament", "vote", "poll", "minister", "nominee", "primary"],
    "economy": ["inflation", "cpi", "fed", "rate hike", "rate cut", "gdp", "recession", "unemployment", "jobs report"],
    "energy": ["oil", "opec", "gas", "pipeline", "crude", "energy"],
    "trade": ["tariff", "sanctions", "trade deal", "exports", "imports"],
    "geopolitics": ["nato", "china", "russia", "ukraine", "iran", "israel", "taiwan", "india", "venezuela"],
}
SPORTS = [" vs", "o/u", "points", "goals", "touchdown", "nba", "nfl", "premier league", "laliga",
          "serie a", "bundesliga", "assists", "rebounds", "innings", "wickets", "match", "game 1", "game 2"]


def _get(params, timeout=45):
    url = GAMMA + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "augury/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def categorise(text):
    t = text.lower()
    if any(s in t for s in SPORTS):
        return None
    best, score = None, 0
    for cat, words in CATEGORY_WORDS.items():
        s = sum(1 for w in words if w in t)
        if s > score:
            best, score = cat, s
    return best


def _outcome(m):
    """Resolved markets carry outcomePrices ['1','0'] for the winning side."""
    try:
        prices = json.loads(m.get("outcomePrices") or "[]")
        outcomes = json.loads(m.get("outcomes") or "[]")
    except json.JSONDecodeError:
        return None
    if len(prices) != 2 or len(outcomes) != 2:
        return None
    if outcomes[0].lower() != "yes":
        return None
    try:
        p0 = float(prices[0])
    except ValueError:
        return None
    if p0 >= 0.99:
        return 1
    if p0 <= 0.01:
        return 0
    return None


def _parse_dt(v):
    """Polymarket is inconsistent: '2026-12-10T18:22:32Z', '2026-12-10 18:22:32.121869+00'."""
    if not v:
        return None
    v = str(v).strip().replace("Z", "+00:00").replace(" ", "T", 1)
    if v.endswith("+00") or v.endswith("-00"):
        v = v + ":00"          # python 3.10 wants +00:00, polymarket sends +00
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _resolved_at(m):
    """When the question actually resolved, as far as we can tell.

    closedTime is the real answer. When it is missing, endDate is only usable if
    it is already in the past; otherwise the market closed early and we do not
    know when, so we record the time we learned it and the question is kept out
    of any historical replay.
    """
    dt = _parse_dt(m.get("closedTime"))
    if dt:
        return utc(dt)
    dt = _parse_dt(m.get("endDate")) or _parse_dt(m.get("endDateIso"))
    now = datetime.now(timezone.utc)
    if dt and dt <= now:
        return utc(dt)
    return utc(now)


# Polymarket tags that carry world questions. Volume ordering on the whole
# closed catalogue just returns player-prop markets, so we ask by tag instead.
TAGS = {
    "79": "conflict", "1396": "geopolitics", "842": "geopolitics", "101426": "geopolitics",
    "1363": "geopolitics", "366": "geopolitics", "101794": "geopolitics",
    "131": "economy", "100328": "economy", "130": "economy", "101249": "economy",
    "370": "economy", "102000": "economy", "101800": "economy", "103917": "economy",
    "311": "trade", "103860": "trade", "101737": "trade",
    "248": "energy", "304": "energy",
}


def fetch_resolved(months_back=7, min_volume=2000.0, page=100, max_pages=20):
    """Closed markets by volume, paged with offset. Volume ordering is the only
    ordering that reliably surfaces world questions instead of the long tail of
    player-prop markets."""
    out, seen = [], set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=months_back * 30)
    batches = []
    for tag, theme in TAGS.items():
        for pg in range(3):
            try:
                batches.append((theme, _get({"closed": "true", "limit": page,
                                             "offset": str(pg * page), "tag_id": tag,
                                             "order": "volume", "ascending": "false"})))
            except Exception as e:
                print(f"  polymarket tag {tag} page {pg}: {e}")
                break
    for theme, batch in batches:
        if not batch:
            continue
        for m in batch:
            qid = "pm_" + (m.get("conditionId") or m.get("id") or "")
            if qid in seen:
                continue
            seen.add(qid)
            if float(m.get("volume") or 0) < min_volume:
                continue
            if _outcome(m) is None:
                continue
            resolved = _resolved_at(m)
            if not resolved or resolved < utc(cutoff):
                continue
            cat = categorise(m.get("question") or "") or theme
            out.append((qid, m, cat))
    return out


def fetch_open(min_volume=5000.0, limit=200):
    try:
        batch = _get({"closed": "false", "active": "true", "limit": limit,
                      "order": "volume", "ascending": "false"})
    except Exception as e:
        print(f"  polymarket open: {e}")
        return []
    out = []
    for m in batch:
        if float(m.get("volume") or 0) < min_volume:
            continue
        cat = categorise(m.get("question") or "")
        if not cat:
            continue
        out.append(("pm_" + (m.get("conditionId") or m.get("id") or ""), m, cat))
    return out


def _yes_price(m):
    try:
        prices = json.loads(m.get("outcomePrices") or "[]")
        outcomes = json.loads(m.get("outcomes") or "[]")
        if len(prices) == 2 and len(outcomes) == 2 and outcomes[0].lower() == "yes":
            return float(prices[0])
    except (json.JSONDecodeError, ValueError):
        pass
    return None


def ingest(store, now=None, months_back=7, min_volume=2000.0):
    now = utc(now or datetime.now(timezone.utc))
    n_res = n_open = n_quote = 0
    for qid, m, cat in fetch_resolved(months_back=months_back, min_volume=min_volume):
        store.add_question(Question(
            id=qid, text=m.get("question", "")[:400], category=cat,
            resolves_on=_resolved_at(m) or now, source="polymarket",
            source_ref=m.get("slug") or "", outcome=_outcome(m), resolved_at=_resolved_at(m)))
        n_res += 1
    for qid, m, cat in fetch_open():
        end_dt = _parse_dt(m.get("endDate"))
        store.add_question(Question(
            id=qid, text=m.get("question", "")[:400], category=cat,
            resolves_on=utc(end_dt) if end_dt else now,
            source="polymarket", source_ref=m.get("slug") or "", outcome=None, resolved_at=None))
        n_open += 1
        price = _yes_price(m)
        if price is not None:
            store.add_quote(MarketQuote(
                id=f"mkt:{qid}:{now}", question_id=qid, ts=now, price=price,
                source="polymarket", ingested_at=now))
            n_quote += 1
    return n_res, n_open, n_quote
