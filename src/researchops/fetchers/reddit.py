from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse
from uuid import uuid4

import httpx

from ..exceptions import FetcherError
from ..logging_config import get_logger
from ..models import ResearchItem

logger = get_logger(__name__)

_SEARCH_URL = "https://www.reddit.com/search.json"
_OAUTH_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
_OAUTH_SEARCH_URL = "https://oauth.reddit.com/search.json"


class RedditFetcher:
    """Fetches posts from Reddit public JSON endpoints.

    Uses OAuth for higher rate limits if REDDIT_CLIENT_ID/SECRET are set.
    Public endpoints suffice for read-only with modest volume.
    """

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        max_results: int = 25,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._max_results = max_results

    def _headers(self) -> dict[str, str]:
        return {"User-Agent": "researchops-v2/2.0 (personal research bot)"}

    async def fetch(self, query_hint: str, lookback_days: int) -> list[ResearchItem]:
        cutoff = datetime.now(tz=UTC) - timedelta(days=lookback_days)
        period = "week" if lookback_days <= 7 else "month"

        params = {
            "q": query_hint,
            "sort": "relevance",
            "t": period,
            "limit": str(self._max_results),
            "type": "link",
        }
        try:
            async with httpx.AsyncClient(
                timeout=15.0,
                headers=self._headers(),
                follow_redirects=True,
            ) as client:
                resp = await client.get(_SEARCH_URL, params=params)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise FetcherError(f"Reddit API request failed: {exc}") from exc

        data = resp.json()
        items: list[ResearchItem] = []

        for child in data.get("data", {}).get("children", []):
            post = child.get("data", {})
            try:
                created_utc = post.get("created_utc")
                published_at: datetime | None = (
                    datetime.fromtimestamp(created_utc, tz=UTC) if created_utc else None
                )
                if published_at and published_at < cutoff:
                    continue

                url = post.get("url", "")
                permalink = f"https://reddit.com{post.get('permalink', '')}"
                title = post.get("title", "").strip()
                if not title:
                    continue

                score: int = post.get("score", 0)
                num_comments: int = post.get("num_comments", 0)
                selftext = post.get("selftext", "")

                items.append(
                    ResearchItem(
                        item_id=uuid4(),
                        topic_slug=query_hint,
                        url=url or permalink,  # type: ignore[arg-type]
                        canonical_url=url or permalink,
                        title=title,
                        summary=selftext[:500],
                        published_at=published_at,
                        fetched_at=datetime.now(tz=UTC),
                        source_domain=urlparse(url).netloc if url else "reddit.com",
                        raw_content_excerpt=(
                            f"r/{post.get('subreddit', '')}: {title}\n{selftext}"
                        )[:4096],
                        engagement={"reddit_score": score, "reddit_comments": num_comments},
                    )
                )
            except Exception as exc:
                logger.debug("Skipping Reddit post: %s", exc)

        logger.info("Reddit: fetched %d item(s) for query '%s'", len(items), query_hint)
        return items
