from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from urllib.parse import quote_plus
from uuid import uuid4

import httpx

from ..exceptions import FetcherError
from ..logging_config import get_logger
from ..models import ResearchItem

logger = get_logger(__name__)

_ATOM_NS = "http://www.w3.org/2005/Atom"
_ARXIV_NS = "http://arxiv.org/schemas/atom"
_API_URL = "http://export.arxiv.org/api/query"


def _canonical(url: str) -> str:
    return re.sub(r"v\d+$", "", url.rstrip("/"))


class ArxivFetcher:
    """Fetches papers from the arXiv Atom feed API."""

    def __init__(self, max_results: int = 50) -> None:
        self._max_results = max_results

    async def fetch(self, query_hint: str, lookback_days: int) -> list[ResearchItem]:
        cutoff = datetime.now(tz=UTC) - timedelta(days=lookback_days)
        params = {
            "search_query": f"all:{quote_plus(query_hint)}",
            "start": "0",
            "max_results": str(self._max_results),
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(_API_URL, params=params)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise FetcherError(f"arXiv API request failed: {exc}") from exc

        return _parse_atom(resp.text, cutoff, query_hint)


def _parse_atom(xml_text: str, cutoff: datetime, topic_slug: str) -> list[ResearchItem]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        logger.error("Failed to parse arXiv Atom feed: %s", exc)
        return []

    items: list[ResearchItem] = []
    for entry in root.findall(f"{{{_ATOM_NS}}}entry"):
        try:
            title_el = entry.find(f"{{{_ATOM_NS}}}title")
            summary_el = entry.find(f"{{{_ATOM_NS}}}summary")
            published_el = entry.find(f"{{{_ATOM_NS}}}published")
            id_el = entry.find(f"{{{_ATOM_NS}}}id")

            if id_el is None or title_el is None:
                continue

            url = (id_el.text or "").strip()
            title = (title_el.text or "").strip().replace("\n", " ")
            summary = (summary_el.text or "").strip() if summary_el is not None else ""
            pub_str = (published_el.text or "").strip() if published_el is not None else ""

            published_at: datetime | None = None
            if pub_str:
                published_at = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                if published_at < cutoff:
                    continue

            canonical = _canonical(url)
            items.append(
                ResearchItem(
                    item_id=uuid4(),
                    topic_slug=topic_slug,
                    url=url,  # type: ignore[arg-type]
                    canonical_url=canonical,
                    title=title,
                    summary=summary[:500],
                    published_at=published_at,
                    fetched_at=datetime.now(tz=UTC),
                    source_domain="arxiv.org",
                    raw_content_excerpt=summary[:4096],
                    engagement={},
                )
            )
        except Exception as exc:
            logger.debug("Skipping arXiv entry due to parse error: %s", exc)

    logger.info("arXiv: fetched %d item(s) for query '%s'", len(items), topic_slug)
    return items
