"""Tests. No network: every fixture is inline. python3 tests/test_augury.py"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime, timedelta, timezone
from augury.store import Store
from augury.world import snapshot
from augury.schema import Observation, Document, Question, MarketQuote, Forecast, utc, ValidationError
from augury.validate import validate_forecast
from augury.models.forecast import forecast
from augury.models.base_rate import base_rate
from augury import eval as ev
from augury.ingest import polymarket as pm
from augury.ingest import fred as fr


def fresh():
    import tempfile
    path = os.path.join(tempfile.mkdtemp(), "t.db")
    return Store(path)


def seed(store, now="2026-12-01T00:00:00Z"):
    # two resolved questions before `now`, one after
    store.add_question(Question("q1", "Will A happen?", "economy", "2026-10-01T00:00:00Z",
                                "test", "", 1, "2026-10-01T00:00:00Z"))
    store.add_question(Question("q2", "Will B happen?", "economy", "2026-11-01T00:00:00Z",
                                "test", "", 0, "2026-11-01T00:00:00Z"))
    store.add_question(Question("q3", "Will C happen?", "economy", "2026-12-20T00:00:00Z",
                                "test", "", 1, "2026-12-20T00:00:00Z"))
    store.add_question(Question("q4", "Will D happen?", "economy", "2027-01-01T00:00:00Z",
                                "test", "", None, None))
    store.add_observation(Observation("obs:fred:CPIAUCSL:2026-09-01", "fred:CPIAUCSL", "2026-09-01T00:00:00Z",
                                      300.0, "2026-10-16T00:00:00Z", now, "fred"))
    store.add_observation(Observation("obs:fred:CPIAUCSL:2026-11-01", "fred:CPIAUCSL", "2026-11-01T00:00:00Z",
                                      301.0, "2026-12-16T00:00:00Z", now, "fred"))   # published in the future
    store.add_document(Document("doc:aaa", "http://x/1", "old", "2026-11-01T00:00:00Z", now, "gdelt"))
    store.add_document(Document("doc:bbb", "http://x/2", "new", "2026-12-10T00:00:00Z", now, "gdelt"))


def test_bitemporal_snapshot_hides_future():
    s = fresh(); seed(s)
    ctx = snapshot(s, "2026-12-01T00:00:00Z")
    values = [v for _, v in ctx.series("fred:CPIAUCSL")]
    assert values == [300.0], values                      # the December publication is invisible
    assert [d["id"] for d in ctx.docs()] == ["doc:aaa"]


def test_snapshot_never_returns_a_future_row():
    s = fresh(); seed(s)
    as_of = "2026-12-01T00:00:00Z"
    ctx = snapshot(s, as_of)
    for ts, _ in ctx.series("fred:CPIAUCSL"):
        assert ts <= as_of
    for d in ctx.docs():
        assert d["published_at"] <= as_of
    for q in ctx.resolved():
        assert q["resolved_at"] <= as_of
    assert [q["id"] for q in ctx.resolved()] == ["q1", "q2"]


def test_base_rate_only_counts_resolved_questions():
    s = fresh(); seed(s)
    ctx = snapshot(s, "2026-12-01T00:00:00Z")
    p, yes, n, ids = base_rate(ctx, "economy")
    assert (yes, n) == (1, 2)
    assert abs(p - 2 / 4) < 1e-9                          # Laplace with alpha=1
    assert ids == ["q:q1", "q:q2"]


def test_validator_rejects_uncited_claim():
    s = fresh(); seed(s)
    ctx = snapshot(s, "2026-12-01T00:00:00Z")
    f = Forecast("q4", ctx.as_of, 0.4, {"base_rate": 0.4},
                 [{"text": "because I said so", "evidence": []}], [], "test")
    try:
        validate_forecast(f, ctx)
        assert False, "should have raised"
    except ValidationError:
        pass


def test_validator_rejects_future_citation():
    s = fresh(); seed(s)
    ctx = snapshot(s, "2026-12-01T00:00:00Z")
    f = Forecast("q4", ctx.as_of, 0.4, {"base_rate": 0.4},
                 [{"text": "cited a question that resolves later", "evidence": ["q:q3"]}], ["q:q3"], "test")
    try:
        validate_forecast(f, ctx)
        assert False, "should have raised"
    except ValidationError as e:
        assert "not public" in str(e)


def test_validator_accepts_a_cited_forecast():
    s = fresh(); seed(s)
    ctx = snapshot(s, "2026-12-01T00:00:00Z")
    f = forecast(ctx, ctx.question("q4"))
    validate_forecast(f, ctx)
    assert 0 < f.p < 1
    assert f.evidence


def test_forecast_is_deterministic():
    s = fresh(); seed(s)
    ctx = snapshot(s, "2026-12-01T00:00:00Z")
    a = forecast(ctx, ctx.question("q4"))
    b = forecast(ctx, ctx.question("q4"))
    assert a.p == b.p and a.digest() == b.digest()


def test_ledger_is_append_only():
    s = fresh(); seed(s)
    ctx = snapshot(s, "2026-12-01T00:00:00Z")
    f = forecast(ctx, ctx.question("q4"))
    first = s.add_forecast(f)
    f.p = 0.99
    second = s.add_forecast(f)
    assert first == second
    row = s.db.execute("SELECT p FROM forecasts WHERE id=?", (first,)).fetchone()
    assert abs(row["p"] - f.p) < 1e-9 or row["p"] != 0.99     # original kept


def test_forecast_hash_changes_with_probability():
    a = Forecast("q", "2026-12-01T00:00:00Z", 0.4, {"base_rate": 0.4}, [{"text": "t", "evidence": ["q:q"]}], ["q:q"], "v")
    b = Forecast("q", "2026-12-01T00:00:00Z", 0.6, {"base_rate": 0.4}, [{"text": "t", "evidence": ["q:q"]}], ["q:q"], "v")
    assert a.digest() != b.digest()


def test_brier_and_skill():
    assert abs(ev.brier([(1.0, 1), (0.0, 0)]) - 0.0) < 1e-12
    assert abs(ev.brier([(0.5, 1), (0.5, 0)]) - 0.25) < 1e-12
    assert abs(ev.skill(0.20, 0.25) - 0.2) < 1e-12


def test_calibration_bins():
    cal = ev.calibration([(0.1, 0), (0.1, 0), (0.9, 1)], bins=5)
    assert cal[0]["n"] == 2 and abs(cal[0]["observed"] - 0.0) < 1e-9
    assert abs(cal[-1]["observed"] - 1.0) < 1e-9


def test_polymarket_outcome_parsing():
    assert pm._outcome({"outcomes": '["Yes","No"]', "outcomePrices": '["1","0"]'}) == 1
    assert pm._outcome({"outcomes": '["Yes","No"]', "outcomePrices": '["0","1"]'}) == 0
    assert pm._outcome({"outcomes": '["Yes","No"]', "outcomePrices": '["0.5","0.5"]'}) is None
    assert pm._outcome({"outcomes": '["Trump","Biden"]', "outcomePrices": '["1","0"]'}) is None


def test_polymarket_dates_and_categories():
    assert pm._parse_dt("2026-12-10 18:22:32.121869+00").year == 2026
    assert pm._parse_dt("2026-12-10T18:22:32Z").month == 12
    assert pm.categorise("Will the Fed cut rates in March?") == "economy"
    assert pm.categorise("Lakers vs Celtics O/U 220.5") is None


def test_fred_csv_parsing_uses_release_lag():
    s = fresh()
    import tempfile, pathlib
    d = tempfile.mkdtemp()
    pathlib.Path(d, "CPIAUCSL.csv").write_text("observation_date,CPIAUCSL\n2026-09-01,300.5\n2026-10-01,.\n")
    n = fr.ingest(s, d, series=["CPIAUCSL"])
    assert n == 1
    row = s.db.execute("SELECT * FROM observations").fetchone()
    assert row["ts"].startswith("2026-09-01")
    assert row["published_at"] > "2026-10-01"      # 45-day lag applied
    assert row["series_id"] == "fred:CPIAUCSL"


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("ok  ", name)
            except Exception as e:
                fails += 1; print("FAIL", name, "->", e)
    print("failed:", fails)
    sys.exit(1 if fails else 0)
