from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, HttpUrl


class Topic(BaseModel):
    slug: str
    title: str
    brief: str
    areas_of_interest: list[str]
    avoid: list[str]
    schedule: str
    recipient: EmailStr
    output_format: Literal["markdown", "html"] = "markdown"
    max_items: int = 15
    lookback_days: int = 7
    ranking_weights: dict[str, float] | None = None


class Source(BaseModel):
    domain: str
    authority: float
    primary_content: Literal["paper", "repo", "post", "release", "video"]
    fetch_method: Literal["api", "rss", "scrape"]
    fetch_endpoint: str | None
    vetted_at: datetime
    valid_until: datetime


class ResearchItem(BaseModel):
    item_id: UUID
    topic_slug: str
    url: HttpUrl
    canonical_url: str
    title: str
    summary: str
    published_at: datetime | None
    fetched_at: datetime
    source_domain: str
    raw_content_excerpt: str
    engagement: dict[str, int]
    scores: dict[str, float] = {}
    composite_score: float = 0.0
    synthesis: str | None = None


class RunLog(BaseModel):
    run_id: UUID
    topic_slug: str
    started_at: datetime
    finished_at: datetime | None
    status: Literal["success", "partial", "failed"]
    items_considered: int
    items_shortlisted: int
    cost_pence: float
    llm_calls: dict[str, dict[str, dict[str, int]]]
    error: str | None
