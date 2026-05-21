from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx

from ..exceptions import FetcherError
from ..logging_config import get_logger
from ..models import ResearchItem

logger = get_logger(__name__)

_SEARCH_URL = "https://api.github.com/search/repositories"


class GitHubFetcher:
    """Fetches trending GitHub repositories via the search API.

    Uses GITHUB_TOKEN if available to raise the rate limit from 60 to 5000/hr.
    """

    def __init__(self, token: str | None = None, max_results: int = 30) -> None:
        self._token = token
        self._max_results = max_results

    def _headers(self) -> dict[str, str]:
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self._token:
            h["Authorization"] = f"Bearer {self._token}"
        return h

    async def fetch(self, query_hint: str, lookback_days: int) -> list[ResearchItem]:
        cutoff = datetime.now(tz=UTC) - timedelta(days=lookback_days)
        cutoff_str = cutoff.strftime("%Y-%m-%d")

        params = {
            "q": f"{query_hint} pushed:>{cutoff_str}",
            "sort": "stars",
            "order": "desc",
            "per_page": str(min(self._max_results, 100)),
        }
        try:
            async with httpx.AsyncClient(timeout=20.0, headers=self._headers()) as client:
                resp = await client.get(_SEARCH_URL, params=params)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise FetcherError(f"GitHub API request failed: {exc}") from exc

        data = resp.json()
        items: list[ResearchItem] = []

        for repo in data.get("items", []):
            try:
                url = repo["html_url"]
                pushed_at = repo.get("pushed_at") or repo.get("updated_at")
                published_at: datetime | None = None
                if pushed_at:
                    published_at = datetime.fromisoformat(pushed_at.replace("Z", "+00:00"))

                stars: int = repo.get("stargazers_count", 0)
                description = repo.get("description") or ""
                excerpt = f"{repo.get('full_name', '')} — {description}\nStars: {stars}"

                items.append(
                    ResearchItem(
                        item_id=uuid4(),
                        topic_slug=query_hint,
                        url=url,  # type: ignore[arg-type]
                        canonical_url=url,
                        title=repo.get("full_name", url),
                        summary=description[:500],
                        published_at=published_at,
                        fetched_at=datetime.now(tz=UTC),
                        source_domain="github.com",
                        raw_content_excerpt=excerpt[:4096],
                        engagement={"stars": stars},
                    )
                )
            except Exception as exc:
                logger.debug("Skipping GitHub repo: %s", exc)

        logger.info("GitHub: fetched %d repo(s) for query '%s'", len(items), query_hint)
        return items
