"""Canonical records. Everything in the store is one of these four things."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, List, Dict
import hashlib, json


def utc(dt) -> str:
    """ISO-8601 in UTC, seconds precision, Z suffix. One format everywhere."""
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


@dataclass
class Observation:
    """A number that was true at `ts` and became public at `published_at`."""
    id: str
    series_id: str
    ts: str
    value: float
    published_at: str
    ingested_at: str
    source: str
    vintage: Optional[str] = None
    backfilled: int = 0


@dataclass
class Document:
    """An article or page. We keep the link, the title and the date, not the text."""
    id: str
    url: str
    title: str
    published_at: str
    ingested_at: str
    source: str
    query: str = ""


@dataclass
class Question:
    id: str
    text: str
    category: str
    resolves_on: str
    source: str
    source_ref: str
    outcome: Optional[int] = None       # 1 = Yes, 0 = No, None = unresolved
    resolved_at: Optional[str] = None


@dataclass
class MarketQuote:
    id: str
    question_id: str
    ts: str
    price: float
    source: str
    ingested_at: str


@dataclass
class Forecast:
    """Append-only. The hash covers everything except itself, so edits show up."""
    question_id: str
    as_of: str
    p: float
    components: Dict[str, float]
    rationale: List[dict]
    evidence: List[str]
    model_version: str
    created_at: str = field(default_factory=lambda: utc(datetime.now(timezone.utc)))
    id: str = ""
    hash: str = ""

    def digest(self) -> str:
        body = json.dumps({
            "question_id": self.question_id, "as_of": self.as_of, "p": round(self.p, 10),
            "components": {k: round(v, 10) for k, v in sorted(self.components.items())},
            "rationale": self.rationale, "evidence": sorted(self.evidence),
            "model_version": self.model_version, "created_at": self.created_at,
        }, sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(body.encode()).hexdigest()


class ValidationError(Exception):
    pass
