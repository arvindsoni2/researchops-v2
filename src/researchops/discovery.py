from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import httpx
from selectolax.parser import HTMLParser

from .exceptions import LLMError
from .llm.base import LLMClient
from .logging_config import get_logger
from .models import Source, Topic

logger = get_logger(__name__)

# TODO(claude): swap to a real search API when DuckDuckGo rate-limits us.
# DuckDuckGo HTML endpoint is free, no API key required, but may throttle heavy use.
_DDG_URL = "https://html.duckduckgo.com/html/"

_KNOWN_AUTHORITY: dict[str, float] = {
    "arxiv.org": 0.95,
    "github.com": 0.85,
    "huggingface.co": 0.90,
    "news.ycombinator.com": 0.70,
    "reddit.com": 0.55,
    "nature.com": 0.95,
    "acm.org": 0.90,
    "ieee.org": 0.90,
}

_BLOCKLIST = {
    "pinterest.com", "facebook.com", "twitter.com", "x.com",
    "instagram.com", "tiktok.com", "quora.com",
}

_CONTENT_FETCH_METHOD = {
    "arxiv.org": ("api", "http://export.arxiv.org/api/query"),
    "github.com": ("api", "https://api.github.com/search/repositories"),
    "news.ycombinator.com": ("api", "https://hn.algolia.com/api/v1/search"),
    "reddit.com": ("api", "https://www.reddit.com/search.json"),
}


async def _ddg_search(query: str, max_results: int) -> list[str]:
    """Return a list of result URLs from DuckDuckGo HTML search."""
    try:
        async with httpx.AsyncClient(
            timeout=15.0,
            headers={"User-Agent": "ResearchOps/2.0 (personal research bot)"},
        ) as client:
            resp = await client.post(_DDG_URL, data={"q": query, "b": ""})
            resp.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("DuckDuckGo search failed: %s", exc)
        return []

    tree = HTMLParser(resp.text)
    urls: list[str] = []
    for link in tree.css("a.result__url"):
        href = link.attributes.get("href", "")
        if href.startswith("http"):
            parsed = urlparse(href)
            if parsed.netloc not in _BLOCKLIST:
                urls.append(href)
        if len(urls) >= max_results:
            break
    return urls


def _classify_domain(domain: str, llm: LLMClient, brief: str) -> Source | None:
    """Ask the local LLM to classify a domain; fall back to heuristics."""
    if domain in _BLOCKLIST:
        return None

    # Fast-path: well-known domains we already know
    if domain in _KNOWN_AUTHORITY:
        method, endpoint = _CONTENT_FETCH_METHOD.get(domain, ("scrape", None))
        now = datetime.now(tz=UTC)
        return Source(
            domain=domain,
            authority=_KNOWN_AUTHORITY[domain],
            primary_content=_guess_content_type(domain),
            fetch_method=method,  # type: ignore[arg-type]
            fetch_endpoint=endpoint,
            vetted_at=now,
            valid_until=now + timedelta(hours=24),
        )

    # Unknown domain — ask local LLM
    prompt = (
        f"You are a research source evaluator. Given this research brief:\n\n{brief[:500]}\n\n"
        f"Evaluate the domain '{domain}' on:\n"
        f"1. authority (0.0 to 1.0): how trustworthy/authoritative is this source?\n"
        f"2. primary_content: one of paper, repo, post, release, video\n"
        f"3. fit (0.0 to 1.0): how well does this source likely match the brief?\n"
        f"Return JSON only."
    )
    schema = {
        "type": "object",
        "properties": {
            "authority": {"type": "number"},
            "primary_content": {"type": "string"},
            "fit": {"type": "number"},
        },
        "required": ["authority", "primary_content", "fit"],
    }
    try:
        result = llm.complete(prompt, schema=schema)
        if not isinstance(result, dict):
            return None
        authority = float(result.get("authority", 0.5))
        content_type = result.get("primary_content", "post")
        fit = float(result.get("fit", 0.5))
        if authority < 0.3 or fit < 0.3:
            logger.debug("Domain %s rejected by LLM (authority=%.2f fit=%.2f)", domain, authority, fit)
            return None
    except (LLMError, ValueError, KeyError) as exc:
        logger.warning("LLM classification failed for %s: %s", domain, exc)
        return None

    now = datetime.now(tz=UTC)
    return Source(
        domain=domain,
        authority=authority,
        primary_content=content_type,  # type: ignore[arg-type]
        fetch_method="scrape",
        fetch_endpoint=None,
        vetted_at=now,
        valid_until=now + timedelta(hours=24),
    )


def _guess_content_type(domain: str) -> str:
    if "arxiv" in domain:
        return "paper"
    if "github" in domain:
        return "repo"
    if "huggingface" in domain:
        return "paper"
    if "hacker" in domain or "ycombinator" in domain:
        return "post"
    return "post"


async def discover_sources(
    topic: Topic,
    llm: LLMClient,
    max_queries: int = 8,
) -> list[Source]:
    """Discover and vet authoritative sources for a topic.

    Performs web searches (up to max_queries), extracts unique domains,
    classifies each via LLM (or heuristics for known domains), and returns
    a vetted Source list sorted by authority.
    """
    queries = _build_queries(topic)[:max_queries]
    seen_domains: set[str] = set()
    sources: list[Source] = []

    for query in queries:
        urls = await _ddg_search(query, max_results=10)
        for url in urls:
            domain = urlparse(url).netloc.removeprefix("www.")
            if domain in seen_domains:
                continue
            seen_domains.add(domain)
            source = _classify_domain(domain, llm, topic.brief)
            if source:
                sources.append(source)

    # Deduplicate by domain (keep highest authority)
    by_domain: dict[str, Source] = {}
    for s in sources:
        if s.domain not in by_domain or s.authority > by_domain[s.domain].authority:
            by_domain[s.domain] = s

    result = sorted(by_domain.values(), key=lambda s: s.authority, reverse=True)
    logger.info("Discovered %d vetted source(s) for topic '%s'", len(result), topic.slug)
    return result


def _build_queries(topic: Topic) -> list[str]:
    """Generate search queries from the topic brief and areas of interest."""
    queries = [topic.title]
    for area in topic.areas_of_interest[:5]:
        queries.append(area)
    # Add a "latest" variant
    queries.append(f"{topic.title} latest research 2026")
    return queries
