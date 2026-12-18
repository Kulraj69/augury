"""SQLite store. Two clocks on every row: when it happened, when we learned it."""
import os, sqlite3, json
from .schema import Observation, Document, Question, MarketQuote, Forecast

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations(
  id TEXT PRIMARY KEY, series_id TEXT NOT NULL, ts TEXT NOT NULL, value REAL NOT NULL,
  published_at TEXT NOT NULL, ingested_at TEXT NOT NULL, source TEXT NOT NULL,
  vintage TEXT, backfilled INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS obs_series ON observations(series_id, ts);
CREATE INDEX IF NOT EXISTS obs_pub ON observations(published_at);

CREATE TABLE IF NOT EXISTS documents(
  id TEXT PRIMARY KEY, url TEXT NOT NULL, title TEXT, published_at TEXT NOT NULL,
  ingested_at TEXT NOT NULL, source TEXT NOT NULL, query TEXT);
CREATE INDEX IF NOT EXISTS doc_pub ON documents(published_at);

CREATE TABLE IF NOT EXISTS questions(
  id TEXT PRIMARY KEY, text TEXT NOT NULL, category TEXT NOT NULL, resolves_on TEXT NOT NULL,
  source TEXT NOT NULL, source_ref TEXT, outcome INTEGER, resolved_at TEXT);
CREATE INDEX IF NOT EXISTS q_resolved ON questions(resolved_at);

CREATE TABLE IF NOT EXISTS market_quotes(
  id TEXT PRIMARY KEY, question_id TEXT NOT NULL, ts TEXT NOT NULL, price REAL NOT NULL,
  source TEXT NOT NULL, ingested_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS mq_q ON market_quotes(question_id, ts);

CREATE TABLE IF NOT EXISTS forecasts(
  id TEXT PRIMARY KEY, question_id TEXT NOT NULL, as_of TEXT NOT NULL, p REAL NOT NULL,
  components TEXT NOT NULL, rationale TEXT NOT NULL, evidence TEXT NOT NULL,
  model_version TEXT NOT NULL, created_at TEXT NOT NULL, hash TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS fc_q ON forecasts(question_id, as_of);

CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    # ---- writes ----
    def add_observation(self, o: Observation):
        self.db.execute(
            "INSERT OR REPLACE INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
            (o.id, o.series_id, o.ts, o.value, o.published_at, o.ingested_at, o.source, o.vintage, o.backfilled))
        self.db.commit()

    def add_document(self, d: Document):
        self.db.execute("INSERT OR REPLACE INTO documents VALUES(?,?,?,?,?,?,?)",
                        (d.id, d.url, d.title, d.published_at, d.ingested_at, d.source, d.query))
        self.db.commit()

    def add_question(self, q: Question):
        self.db.execute("INSERT OR REPLACE INTO questions VALUES(?,?,?,?,?,?,?,?)",
                        (q.id, q.text, q.category, q.resolves_on, q.source, q.source_ref, q.outcome, q.resolved_at))
        self.db.commit()

    def add_quote(self, m: MarketQuote):
        self.db.execute("INSERT OR REPLACE INTO market_quotes VALUES(?,?,?,?,?,?)",
                        (m.id, m.question_id, m.ts, m.price, m.source, m.ingested_at))
        self.db.commit()

    def add_forecast(self, f: Forecast) -> str:
        """Append-only: a second forecast for the same (question, as_of) is refused."""
        f.hash = f.digest()
        f.id = f.id or f"fc_{f.hash[7:23]}"
        row = self.db.execute("SELECT id FROM forecasts WHERE question_id=? AND as_of=?",
                              (f.question_id, f.as_of)).fetchone()
        if row:
            return row["id"]
        self.db.execute("INSERT INTO forecasts VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (f.id, f.question_id, f.as_of, f.p, json.dumps(f.components),
                         json.dumps(f.rationale), json.dumps(f.evidence), f.model_version,
                         f.created_at, f.hash))
        self.db.commit()
        return f.id

    def set_meta(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v)))
        self.db.commit()

    def get_meta(self, k, default=None):
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
        return r["value"] if r else default

    # ---- reads used by the world model ----
    def count(self, table):
        return self.db.execute(f"SELECT count(*) c FROM {table}").fetchone()["c"]
