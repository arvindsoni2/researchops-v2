from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser
from uuid import uuid4

import httpx
from selectolax.parser import HTMLParser

from ..exceptions import FetcherError
from ..logging_config import get_logger
from ..models import ResearchItem

logger = get_logger(__name__)

_USER_AGENT = "ResearchOps/2.0 (personal research bot; respects robots.txt)"


def _robots_allows(base_url: str, path: str) -> bool:
    """Check robots.txt; returns True (allow) if robots.txt is unreachable."""
    robots_url = urljoin(base_url, "/robots.txt")
    rp = RobotFileParser()
    rp.set_url(robots_url)
    try:
        import urllib.request

        with urllib.request.urlopen(robots_url, timeout=5) as f:
            rp.parse(f.read().decode("utf-8", errors="replace").splitlines())
    except Exception:
        return True  # robots.txt inaccessible — assume allowed
    return rp.can_fetch(_USER_AGENT, path)


class HtmlFetcher:
    """Last-resort HTML scraper.

    Respects robots.txt. Use only when no API or RSS is available.
    """

    def __init__(self, url: str) -> None:
        self._url = url
        parsed = urlparse(url)
        self._domain = parsed.netloc
        self._base = f"{parsed.scheme}://{parsed.netloc}"
        self._path = parsed.path or "/"

    async def fetch(self, query_hint: str, lookback_days: int) -> list[ResearchItem]:
        if not _robots_allows(self._base, self._path):
            logger.warning("robots.txt disallows scraping %s — skipping", self._url)
            return []

        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                headers={"User-Agent": _USER_AGENT},
                follow_redirects=True,
            ) as client:
                resp = await client.get(self._url)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise FetcherError(f"HTML fetch failed for {self._url}: {exc}") from exc

        tree = HTMLParser(resp.text)
        # Remove non-content nodes
        for tag in tree.css("script, style, nav, footer, header"):
            tag.decompose()

        title_el = tree.css_first("title")
        title = title_el.text() if title_el else self._url

        # Extract body text (up to 4 KB for excerpt)
        body = tree.css_first("body")
        text = body.text(separator=" ").strip() if body else ""
        excerpt = text[:4096]

        items = [
            ResearchItem(
                item_id=uuid4(),
                topic_slug=query_hint,
                url=self._url,  # type: ignore[arg-type]
                canonical_url=self._url,
                title=title.strip(),
                summary=text[:500],
                published_at=None,
                fetched_at=datetime.now(tz=UTC),
                source_domain=self._domain,
                raw_content_excerpt=excerpt,
                engagement={},
            )
        ]
        logger.info("HTML: scraped %s", self._url)
        return items
