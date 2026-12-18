"""The world model: one entry point, snapshot(as_of).

Every model reads through this object and nothing else. It cannot return a row
that became public after `as_of`, and the canary in the tests checks that claim
against the database rather than trusting this file.
"""
from dataclasses import dataclass
from typing import List, Optional, Tuple
from .schema import utc, parse
from .store import Store


@dataclass
class Ctx:
    store: Store
    as_of: str

    # ---- series ----
    def series(self, series_id: str, limit: int = 400) -> List[Tuple[str, float]]:
        rows = self.store.db.execute(
            "SELECT ts, value FROM observations WHERE series_id=? AND published_at<=? "
            "ORDER BY ts DESC LIMIT ?", (series_id, self.as_of, limit)).fetchall()
        return [(r["ts"], r["value"]) for r in reversed(rows)]

    def observation_ids(self, series_id: str, limit: int = 400) -> List[str]:
        rows = self.store.db.execute(
            "SELECT id FROM observations WHERE series_id=? AND published_at<=? "
            "ORDER BY ts DESC LIMIT ?", (series_id, self.as_of, limit)).fetchall()
        return [r["id"] for r in reversed(rows)]

    def series_ids(self, prefix: str = "") -> List[str]:
        rows = self.store.db.execute(
            "SELECT DISTINCT series_id FROM observations WHERE published_at<=? AND series_id LIKE ? "
            "ORDER BY series_id", (self.as_of, prefix + "%")).fetchall()
        return [r["series_id"] for r in rows]

    # ---- documents ----
    def docs(self, query: str = "", limit: int = 200) -> List[dict]:
        rows = self.store.db.execute(
            "SELECT id, url, title, published_at, source FROM documents "
            "WHERE published_at<=? AND query LIKE ? ORDER BY published_at DESC LIMIT ?",
            (self.as_of, f"%{query}%", limit)).fetchall()
        return [dict(r) for r in rows]

    # ---- markets ----
    def market_price(self, question_id: str) -> Optional[float]:
        r = self.store.db.execute(
            "SELECT price FROM market_quotes WHERE question_id=? AND ts<=? ORDER BY ts DESC LIMIT 1",
            (question_id, self.as_of)).fetchone()
        return r["price"] if r else None

    # ---- questions ----
    def question(self, qid: str) -> Optional[dict]:
        r = self.store.db.execute("SELECT * FROM questions WHERE id=?", (qid,)).fetchone()
        return dict(r) if r else None

    def resolved(self, category: Optional[str] = None) -> List[dict]:
        """Questions that had already resolved at `as_of`. This is what a base rate may see."""
        q = ("SELECT * FROM questions WHERE resolved_at IS NOT NULL AND resolved_at<=? AND outcome IS NOT NULL")
        args = [self.as_of]
        if category:
            q += " AND category=?"
            args.append(category)
        return [dict(r) for r in self.store.db.execute(q, args).fetchall()]

    def open_questions(self) -> List[dict]:
        return [dict(r) for r in self.store.db.execute(
            "SELECT * FROM questions WHERE outcome IS NULL ORDER BY resolves_on").fetchall()]

    # ---- evidence lookup, used by the validator ----
    def evidence_visible(self, ev_id: str) -> bool:
        """Is this citation public at as_of? The prefix is stripped here; passing
        the prefixed id straight into the query silently matches nothing."""
        kind, _, key = ev_id.partition(":")
        if kind == "doc":
            r = self.store.db.execute("SELECT published_at FROM documents WHERE id=?", (ev_id,)).fetchone()
            return bool(r) and r["published_at"] <= self.as_of
        if kind == "obs":
            r = self.store.db.execute("SELECT published_at FROM observations WHERE id=?", (ev_id,)).fetchone()
            return bool(r) and r["published_at"] <= self.as_of
        if kind == "q":
            r = self.store.db.execute("SELECT resolved_at FROM questions WHERE id=?", (key,)).fetchone()
            return bool(r) and r["resolved_at"] is not None and r["resolved_at"] <= self.as_of
        if kind == "mkt":
            r = self.store.db.execute("SELECT ts FROM market_quotes WHERE id=?", (ev_id,)).fetchone()
            return bool(r) and r["ts"] <= self.as_of
        return False


def snapshot(store: Store, as_of) -> Ctx:
    return Ctx(store=store, as_of=utc(as_of))
