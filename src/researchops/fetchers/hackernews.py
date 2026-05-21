from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx

from ..exceptions import FetcherError
from ..logging_config import get_logger
from ..models import ResearchItem

logger = get_logger(__name__)

_ALGOLIA_URL = "https://hn.algolia.com/api/v1/search"


class HackerNewsFetcher:
    """Fetches posts from HN via the Algolia search API."""

    def __init__(self, max_results: int = 30) -> None:
        self._max_results = max_results

    async def fetch(self, query_hint: str, lookback_days: int) -> list[ResearchItem]:
        cutoff = datetime.now(tz=UTC) - timedelta(days=lookback_days)
        cutoff_ts = int(cutoff.timestamp())

        params = {
            "query": query_hint,
            "tags": "story",
            "numericFilters": f"created_at_i>{cutoff_ts}",
            "hitsPerPage": str(self._max_results),
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(_ALGOLIA_URL, params=params)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise FetcherError(f"HN Algolia API request failed: {exc}") from exc

        data = resp.json()
        items: list[ResearchItem] = []

        for hit in data.get("hits", []):
            try:
                url = hit.get("url") or f"https://news.ycombinator.com/item?id={hit['objectID']}"
                title = hit.get("title", "").strip()
                if not title:
                    continue

                created_ts = hit.get("created_at_i")
                published_at: datetime | None = (
                    datetime.fromtimestamp(created_ts, tz=UTC) if created_ts else None
                )

                points: int = hit.get("points") or 0
                num_comments: int = hit.get("num_comments") or 0

                items.append(
                    ResearchItem(
                        item_id=uuid4(),
                        topic_slug=query_hint,
                        url=url,  # type: ignore[arg-type]
                        canonical_url=url,
                        title=title,
                        summary=hit.get("story_text", "")[:500],
                        published_at=published_at,
                        fetched_at=datetime.now(tz=UTC),
                        source_domain="news.ycombinator.com",
                        raw_content_excerpt=f"HN: {title}\nPoints: {points} | Comments: {num_comments}",
                        engagement={"hn_points": points, "hn_comments": num_comments},
                    )
                )
            except Exception as exc:
                logger.debug("Skipping HN hit: %s", exc)

        logger.info("HN: fetched %d item(s) for query '%s'", len(items), query_hint)
        return items
