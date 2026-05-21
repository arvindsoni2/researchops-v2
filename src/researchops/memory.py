from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from .logging_config import get_logger
from .models import Source

logger = get_logger(__name__)

_DB_PATH = Path("researchops.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS topics (
    slug TEXT PRIMARY KEY,
    last_success_at TIMESTAMP,
    last_failure_at TIMESTAMP,
    file_hash TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    topic_slug TEXT NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    status TEXT NOT NULL,
    cost_pence REAL NOT NULL DEFAULT 0,
    items_considered INTEGER,
    items_shortlisted INTEGER,
    error TEXT,
    log_path TEXT,
    FOREIGN KEY (topic_slug) REFERENCES topics(slug)
);

CREATE TABLE IF NOT EXISTS seen_items (
    topic_slug TEXT NOT NULL,
    canonical_url TEXT NOT NULL,
    title_hash TEXT NOT NULL,
    first_seen_at TIMESTAMP NOT NULL,
    last_score REAL,
    PRIMARY KEY (topic_slug, canonical_url)
);

CREATE TABLE IF NOT EXISTS sources_cache (
    topic_slug TEXT NOT NULL,
    domain TEXT NOT NULL,
    authority REAL NOT NULL,
    primary_content TEXT NOT NULL,
    fetch_method TEXT NOT NULL,
    fetch_endpoint TEXT,
    vetted_at TIMESTAMP NOT NULL,
    valid_until TIMESTAMP NOT NULL,
    PRIMARY KEY (topic_slug, domain)
);

CREATE TABLE IF NOT EXISTS cost_ledger (
    run_id TEXT PRIMARY KEY,
    date_local DATE NOT NULL,
    cost_pence REAL NOT NULL,
    provider TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_cost_ledger_date ON cost_ledger(date_local);
CREATE INDEX IF NOT EXISTS idx_seen_items_topic ON seen_items(topic_slug);
"""


class Memory:
    def __init__(self, db_path: Path = _DB_PATH) -> None:
        self._db_path = db_path

    @contextmanager
    def _conn(self) -> Generator[sqlite3.Connection, None, None]:
        con = sqlite3.connect(self._db_path)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def init_schema(self) -> None:
        with self._conn() as con:
            con.executescript(_SCHEMA)
        logger.info("Database schema initialised at %s", self._db_path)

    def _title_hash(self, title: str) -> str:
        return hashlib.sha256(title.strip().lower().encode()).hexdigest()[:16]

    def mark_seen(self, topic_slug: str, canonical_url: str, title: str, score: float) -> None:
        with self._conn() as con:
            con.execute(
                """
                INSERT INTO seen_items (topic_slug, canonical_url, title_hash, first_seen_at, last_score)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (topic_slug, canonical_url) DO UPDATE SET last_score = excluded.last_score
                """,
                (
                    topic_slug,
                    canonical_url,
                    self._title_hash(title),
                    datetime.now(tz=UTC).isoformat(),
                    score,
                ),
            )

    def is_seen(self, topic_slug: str, canonical_url: str) -> bool:
        with self._conn() as con:
            row = con.execute(
                "SELECT 1 FROM seen_items WHERE topic_slug = ? AND canonical_url = ?",
                (topic_slug, canonical_url),
            ).fetchone()
        return row is not None

    def record_run(
        self,
        run_id: str,
        topic_slug: str,
        started_at: datetime,
        finished_at: datetime | None,
        status: str,
        cost_pence: float,
        items_considered: int,
        items_shortlisted: int,
        error: str | None,
        log_path: str | None,
    ) -> None:
        with self._conn() as con:
            con.execute(
                "INSERT OR IGNORE INTO topics (slug) VALUES (?)",
                (topic_slug,),
            )
            con.execute(
                """
                INSERT OR REPLACE INTO runs
                  (run_id, topic_slug, started_at, finished_at, status,
                   cost_pence, items_considered, items_shortlisted, error, log_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    topic_slug,
                    started_at.isoformat(),
                    finished_at.isoformat() if finished_at else None,
                    status,
                    cost_pence,
                    items_considered,
                    items_shortlisted,
                    error,
                    log_path,
                ),
            )
            if status == "success":
                con.execute(
                    "UPDATE topics SET last_success_at = ? WHERE slug = ?",
                    (finished_at.isoformat() if finished_at else None, topic_slug),
                )
            else:
                con.execute(
                    "UPDATE topics SET last_failure_at = ? WHERE slug = ?",
                    (finished_at.isoformat() if finished_at else None, topic_slug),
                )

    def last_success(self, topic_slug: str) -> datetime | None:
        with self._conn() as con:
            row = con.execute(
                "SELECT last_success_at FROM topics WHERE slug = ?",
                (topic_slug,),
            ).fetchone()
        if row and row["last_success_at"]:
            return datetime.fromisoformat(row["last_success_at"])
        return None

    def today_cost_pence(self) -> float:
        today = date.today().isoformat()
        with self._conn() as con:
            row = con.execute(
                "SELECT COALESCE(SUM(cost_pence), 0) AS total FROM cost_ledger WHERE date_local = ?",
                (today,),
            ).fetchone()
        return float(row["total"]) if row else 0.0

    def add_cost(self, run_id: str, pence: float, provider: str) -> None:
        today = date.today().isoformat()
        with self._conn() as con:
            # Upsert — accumulate if same run_id + provider appears more than once
            existing = con.execute(
                "SELECT cost_pence FROM cost_ledger WHERE run_id = ?", (run_id,)
            ).fetchone()
            if existing:
                con.execute(
                    "UPDATE cost_ledger SET cost_pence = cost_pence + ? WHERE run_id = ?",
                    (pence, run_id),
                )
            else:
                con.execute(
                    "INSERT INTO cost_ledger (run_id, date_local, cost_pence, provider) VALUES (?, ?, ?, ?)",
                    (run_id, today, pence, provider),
                )

    def cache_sources(self, topic_slug: str, sources: list[Source]) -> None:
        with self._conn() as con:
            for s in sources:
                con.execute(
                    """
                    INSERT OR REPLACE INTO sources_cache
                      (topic_slug, domain, authority, primary_content,
                       fetch_method, fetch_endpoint, vetted_at, valid_until)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        topic_slug,
                        s.domain,
                        s.authority,
                        s.primary_content,
                        s.fetch_method,
                        s.fetch_endpoint,
                        s.vetted_at.isoformat(),
                        s.valid_until.isoformat(),
                    ),
                )

    def get_cached_sources(self, topic_slug: str) -> list[Source]:
        now = datetime.now(tz=UTC)
        with self._conn() as con:
            rows = con.execute(
                "SELECT * FROM sources_cache WHERE topic_slug = ? AND valid_until > ?",
                (topic_slug, now.isoformat()),
            ).fetchall()
        return [
            Source(
                domain=r["domain"],
                authority=r["authority"],
                primary_content=r["primary_content"],
                fetch_method=r["fetch_method"],
                fetch_endpoint=r["fetch_endpoint"],
                vetted_at=datetime.fromisoformat(r["vetted_at"]),
                valid_until=datetime.fromisoformat(r["valid_until"]),
            )
            for r in rows
        ]

    def get_recent_embeddings(
        self, topic_slug: str, days: int = 30
    ) -> list[tuple[str, str]]:
        """Return (canonical_url, title_hash) for items seen in the last N days."""
        from datetime import timedelta

        cutoff = (datetime.now(tz=UTC) - timedelta(days=days)).isoformat()
        with self._conn() as con:
            rows = con.execute(
                """
                SELECT canonical_url, title_hash FROM seen_items
                WHERE topic_slug = ? AND first_seen_at > ?
                """,
                (topic_slug, cutoff),
            ).fetchall()
        return [(r["canonical_url"], r["title_hash"]) for r in rows]

    def cost_by_provider(self, days: int = 30) -> dict[str, float]:
        from datetime import timedelta

        cutoff = (date.today() - timedelta(days=days)).isoformat()
        with self._conn() as con:
            rows = con.execute(
                """
                SELECT provider, SUM(cost_pence) AS total
                FROM cost_ledger WHERE date_local >= ?
                GROUP BY provider
                """,
                (cutoff,),
            ).fetchall()
        return {r["provider"]: float(r["total"]) for r in rows}
