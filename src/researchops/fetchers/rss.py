from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from uuid import uuid4

import feedparser
import httpx

from ..exceptions import FetcherError
from ..logging_config import get_logger
from ..models import ResearchItem

logger = get_logger(__name__)


class RssFetcher:
    """Generic RSS/Atom feed fetcher."""

    def __init__(self, feed_url: str) -> None:
        self._feed_url = feed_url
        self._domain = urlparse(feed_url).netloc

    async def fetch(self, query_hint: str, lookback_days: int) -> list[ResearchItem]:
        cutoff = datetime.now(tz=UTC) - timedelta(days=lookback_days)

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.get(self._feed_url)
                resp.raise_for_status()
            raw = resp.text
        except httpx.HTTPError as exc:
            raise FetcherError(f"RSS fetch failed for {self._feed_url}: {exc}") from exc

        feed = feedparser.parse(raw)
        items: list[ResearchItem] = []

        for entry in feed.entries:
            try:
                url = entry.get("link", "")
                title = entry.get("title", "").strip()
                if not url or not title:
                    continue

                published_at: datetime | None = None
                if hasattr(entry, "published"):
                    try:
                        published_at = parsedate_to_datetime(entry.published)
                        if published_at.tzinfo is None:
                            published_at = published_at.replace(tzinfo=UTC)
                    except Exception:
                        pass
                if published_at and published_at < cutoff:
                    continue

                summary = entry.get("summary", "")
                items.append(
                    ResearchItem(
                        item_id=uuid4(),
                        topic_slug=query_hint,
                        url=url,  # type: ignore[arg-type]
                        canonical_url=url,
                        title=title,
                        summary=summary[:500],
                        published_at=published_at,
                        fetched_at=datetime.now(tz=UTC),
                        source_domain=self._domain,
                        raw_content_excerpt=summary[:4096],
                        engagement={},
                    )
                )
            except Exception as exc:
                logger.debug("Skipping RSS entry from %s: %s", self._feed_url, exc)

        logger.info("RSS %s: fetched %d item(s)", self._feed_url, len(items))
        return items
