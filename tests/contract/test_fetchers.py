from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from researchops.fetchers.arxiv import ArxivFetcher
from researchops.fetchers.github import GitHubFetcher
from researchops.fetchers.hackernews import HackerNewsFetcher
from researchops.fetchers.reddit import RedditFetcher
from researchops.models import ResearchItem

# Timestamps that are always within the last 7 days relative to system clock
_NOW_TS = int(datetime.now(tz=UTC).timestamp())
_ONE_DAY_AGO_TS = _NOW_TS - 86400
_ONE_DAY_AGO_DT = (datetime.now(tz=UTC) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

# ---------------------------------------------------------------------------
# Fixture: minimal valid Atom feed from arXiv
# ---------------------------------------------------------------------------

ARXIV_ATOM = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2505.12345</id>
    <title>Attention Is All You Need v2</title>
    <summary>A new approach to attention mechanisms in transformers.</summary>
    <published>{_ONE_DAY_AGO_DT}</published>
  </entry>
</feed>"""

GITHUB_SEARCH = {
    "items": [
        {
            "html_url": "https://github.com/example/cool-repo",
            "full_name": "example/cool-repo",
            "description": "A cool AI repo",
            "stargazers_count": 1500,
            "pushed_at": _ONE_DAY_AGO_DT,
        }
    ]
}

HN_SEARCH = {
    "hits": [
        {
            "objectID": "123456",
            "title": "New AI framework released",
            "url": "https://example.com/ai-framework",
            "points": 350,
            "num_comments": 88,
            "created_at_i": _ONE_DAY_AGO_TS,
        }
    ]
}

REDDIT_SEARCH = {
    "data": {
        "children": [
            {
                "data": {
                    "title": "Amazing new ML paper",
                    "url": "https://arxiv.org/abs/2505.99999",
                    "permalink": "/r/MachineLearning/comments/abc123/amazing_new_ml_paper/",
                    "score": 420,
                    "num_comments": 55,
                    "created_utc": _ONE_DAY_AGO_TS,
                    "subreddit": "MachineLearning",
                    "selftext": "",
                }
            }
        ]
    }
}


# ---------------------------------------------------------------------------
# arXiv fetcher
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_arxiv_fetcher_returns_items() -> None:
    with respx.mock:
        respx.get("http://export.arxiv.org/api/query").mock(
            return_value=httpx.Response(200, text=ARXIV_ATOM)
        )
        fetcher = ArxivFetcher()
        items = await fetcher.fetch("transformers", lookback_days=7)

    assert len(items) >= 1
    assert items[0].title == "Attention Is All You Need v2"
    assert items[0].source_domain == "arxiv.org"
    assert isinstance(items[0], ResearchItem)


@pytest.mark.asyncio
async def test_arxiv_fetcher_empty_feed() -> None:
    empty_feed = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom"></feed>"""
    with respx.mock:
        respx.get("http://export.arxiv.org/api/query").mock(
            return_value=httpx.Response(200, text=empty_feed)
        )
        fetcher = ArxivFetcher()
        items = await fetcher.fetch("nothing", lookback_days=7)
    assert items == []


# ---------------------------------------------------------------------------
# GitHub fetcher
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_github_fetcher_returns_items() -> None:
    with respx.mock:
        respx.get("https://api.github.com/search/repositories").mock(
            return_value=httpx.Response(200, json=GITHUB_SEARCH)
        )
        fetcher = GitHubFetcher()
        items = await fetcher.fetch("AI agents", lookback_days=7)

    assert len(items) == 1
    assert items[0].source_domain == "github.com"
    assert items[0].engagement["stars"] == 1500


@pytest.mark.asyncio
async def test_github_fetcher_empty_results() -> None:
    with respx.mock:
        respx.get("https://api.github.com/search/repositories").mock(
            return_value=httpx.Response(200, json={"items": []})
        )
        fetcher = GitHubFetcher()
        items = await fetcher.fetch("obscure query", lookback_days=7)
    assert items == []


# ---------------------------------------------------------------------------
# HackerNews fetcher
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_hn_fetcher_returns_items() -> None:
    with respx.mock:
        respx.get("https://hn.algolia.com/api/v1/search").mock(
            return_value=httpx.Response(200, json=HN_SEARCH)
        )
        fetcher = HackerNewsFetcher()
        items = await fetcher.fetch("AI framework", lookback_days=7)

    assert len(items) == 1
    assert items[0].title == "New AI framework released"
    assert items[0].engagement["hn_points"] == 350
    assert items[0].source_domain == "news.ycombinator.com"


@pytest.mark.asyncio
async def test_hn_fetcher_no_url_uses_hn_link() -> None:
    no_url_hit = {
        "hits": [
            {
                "objectID": "999",
                "title": "Ask HN: something",
                "points": 10,
                "num_comments": 5,
                "created_at_i": 1747699200,
                # no 'url' key
            }
        ]
    }
    with respx.mock:
        respx.get("https://hn.algolia.com/api/v1/search").mock(
            return_value=httpx.Response(200, json=no_url_hit)
        )
        fetcher = HackerNewsFetcher()
        items = await fetcher.fetch("ask HN", lookback_days=7)
    assert len(items) == 1
    assert "ycombinator.com" in str(items[0].url)


# ---------------------------------------------------------------------------
# Reddit fetcher
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reddit_fetcher_returns_items() -> None:
    with respx.mock:
        respx.get("https://www.reddit.com/search.json").mock(
            return_value=httpx.Response(200, json=REDDIT_SEARCH)
        )
        fetcher = RedditFetcher()
        items = await fetcher.fetch("machine learning", lookback_days=7)

    assert len(items) == 1
    assert items[0].title == "Amazing new ML paper"
    assert items[0].engagement["reddit_score"] == 420


@pytest.mark.asyncio
async def test_reddit_fetcher_empty() -> None:
    with respx.mock:
        respx.get("https://www.reddit.com/search.json").mock(
            return_value=httpx.Response(200, json={"data": {"children": []}})
        )
        fetcher = RedditFetcher()
        items = await fetcher.fetch("nothing", lookback_days=7)
    assert items == []
