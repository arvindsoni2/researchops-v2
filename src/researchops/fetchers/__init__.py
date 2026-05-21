"""Source fetcher implementations. Each implements the Fetcher protocol."""

from .arxiv import ArxivFetcher
from .base import Fetcher
from .github import GitHubFetcher
from .hackernews import HackerNewsFetcher
from .html import HtmlFetcher
from .reddit import RedditFetcher
from .rss import RssFetcher

__all__ = [
    "Fetcher",
    "ArxivFetcher",
    "GitHubFetcher",
    "HackerNewsFetcher",
    "RedditFetcher",
    "RssFetcher",
    "HtmlFetcher",
]
