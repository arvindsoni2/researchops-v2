from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .budget import BudgetGuard
from .config import Settings
from .discovery import discover_sources
from .exceptions import BudgetExceeded
from .fetchers import (
    ArxivFetcher,
    GitHubFetcher,
    HackerNewsFetcher,
    HtmlFetcher,
    RedditFetcher,
    RssFetcher,
)
from .llm.anthropic_client import AnthropicClient
from .llm.ollama_client import OllamaClient
from .logging_config import get_logger
from .mailer import Mailer
from .memory import Memory
from .models import ResearchItem, RunLog, Source, Topic
from .render import Renderer
from .scoring import compute_composite
from .synthesis import synthesise

logger = get_logger(__name__)


class Orchestrator:
    """Linear 8-step pipeline: discover → collect → dedup → score → synthesise → render → mail → persist."""

    def __init__(self, memory: Memory, settings: Settings) -> None:
        self._memory = memory
        self._settings = settings

    def run(self, topic: Topic, dry_run: bool = False) -> RunLog:
        run_id = str(uuid4())
        started_at = datetime.now(tz=UTC)
        status = "failed"
        error: str | None = None
        items_considered = 0
        items_shortlisted = 0

        ollama = OllamaClient(
            host=self._settings.ollama_host,
            model=self._settings.ollama_model,
        )
        haiku = AnthropicClient(
            api_key=self._settings.anthropic_api_key.get_secret_value(),
            model=self._settings.anthropic_model,
            run_id=run_id,
            memory=self._memory,
        )
        budget = BudgetGuard(
            max_search_queries=self._settings.max_search_queries_per_run,
            max_haiku_tokens=self._settings.max_haiku_tokens_per_run,
            daily_ceiling_pence=self._settings.daily_cost_ceiling_pence,
            today_spent_pence=self._memory.today_cost_pence(),
        )
        renderer = Renderer()

        shortlisted: list[ResearchItem] = []
        sources: list[Source] = []

        try:
            budget.check_daily_ceiling()

            # Step 1 — Source Discoverer
            t0 = time.monotonic()
            sources = self._step_discover(topic, ollama, budget)
            logger.info("Step 1 discover: %.1fs, %d sources", time.monotonic() - t0, len(sources))

            # Step 2 — Collector Pool
            t0 = time.monotonic()
            raw_items = self._step_collect(topic, sources)
            items_considered = len(raw_items)
            logger.info("Step 2 collect: %.1fs, %d items", time.monotonic() - t0, items_considered)

            # Step 3 — Deduper + Filter
            t0 = time.monotonic()
            filtered = self._step_dedup_filter(topic, raw_items)
            logger.info("Step 3 filter: %.1fs, %d items remain", time.monotonic() - t0, len(filtered))

            # Step 4 — Scorer
            t0 = time.monotonic()
            authority_map = {s.domain: s.authority for s in sources}
            seen_texts = [url for url, _ in self._memory.get_recent_embeddings(topic.slug, 30)]
            scored = self._step_score(topic, filtered, authority_map, seen_texts, ollama)
            logger.info("Step 4 score: %.1fs", time.monotonic() - t0)

            # Sort and shortlist top-N
            scored.sort(key=lambda x: x.composite_score, reverse=True)
            shortlisted = scored[: topic.max_items]
            items_shortlisted = len(shortlisted)

            # Step 5 — Synthesiser (top-N only, cloud LLM)
            t0 = time.monotonic()
            shortlisted = self._step_synthesise(topic, shortlisted, haiku, budget)
            logger.info("Step 5 synthesise: %.1fs", time.monotonic() - t0)

            # Step 6 — Renderer
            t0 = time.monotonic()
            run_log_partial = RunLog(
                run_id=run_id,
                topic_slug=topic.slug,
                started_at=started_at,
                finished_at=None,
                status="success",
                items_considered=items_considered,
                items_shortlisted=items_shortlisted,
                cost_pence=0.0,
                llm_calls={"anthropic": {"haiku": haiku.total_tokens}},
                error=None,
            )
            markdown = renderer.render_digest(topic, shortlisted, sources, run_log_partial)
            html_body: str | None = None
            if topic.output_format == "html":
                html_body = renderer._to_html(markdown)
            renderer.write_archive(topic, run_log_partial, markdown)
            logger.info("Step 6 render: %.1fs", time.monotonic() - t0)

            # Step 7 — Mailer
            if not dry_run:
                t0 = time.monotonic()
                mailer = Mailer(self._settings)
                mailer.send_digest(topic, markdown, html_body)
                logger.info("Step 7 mail: %.1fs", time.monotonic() - t0)
            else:
                logger.info("Step 7 mail: skipped (dry_run=True)")

            status = "success"

        except BudgetExceeded as exc:
            error = str(exc)
            status = "partial"
            logger.warning("Run %s partial — budget: %s", run_id, exc)
            raise

        except Exception as exc:
            error = str(exc)
            status = "failed"
            logger.error("Run %s failed: %s", run_id, exc, exc_info=True)
            raise

        finally:
            # Step 8 — Memory writer (always runs)
            finished_at = datetime.now(tz=UTC)
            log_path = self._write_run_log(
                run_id=run_id,
                topic=topic,
                started_at=started_at,
                finished_at=finished_at,
                status=status,
                items_considered=items_considered,
                items_shortlisted=items_shortlisted,
                shortlisted=shortlisted,
                haiku=haiku,
                error=error,
            )
            self._memory.record_run(
                run_id=run_id,
                topic_slug=topic.slug,
                started_at=started_at,
                finished_at=finished_at,
                status=status,
                cost_pence=self._memory.today_cost_pence(),
                items_considered=items_considered,
                items_shortlisted=items_shortlisted,
                error=error,
                log_path=str(log_path) if log_path else None,
            )
            for item in shortlisted:
                self._memory.mark_seen(
                    topic_slug=topic.slug,
                    canonical_url=item.canonical_url,
                    title=item.title,
                    score=item.composite_score,
                )
            self._memory.cache_sources(topic.slug, sources)

        return RunLog(
            run_id=run_id,
            topic_slug=topic.slug,
            started_at=started_at,
            finished_at=finished_at,
            status=status,
            items_considered=items_considered,
            items_shortlisted=items_shortlisted,
            cost_pence=self._memory.today_cost_pence(),
            llm_calls={"anthropic": {"haiku": haiku.total_tokens}},
            error=error,
        )

    # ------------------------------------------------------------------
    # Private step methods
    # ------------------------------------------------------------------

    def _step_discover(
        self, topic: Topic, llm: OllamaClient, budget: BudgetGuard
    ) -> list[Source]:
        cached = self._memory.get_cached_sources(topic.slug)
        if cached:
            logger.info("Using %d cached source(s) for %s", len(cached), topic.slug)
            return cached

        budget.consume_query(count=len(topic.areas_of_interest[:5]) + 2)
        return asyncio.run(
            discover_sources(topic, llm, max_queries=budget.queries_remaining + 1)
        )

    def _step_collect(self, topic: Topic, sources: list[Source]) -> list[ResearchItem]:
        """Fetch items concurrently from all vetted sources."""

        async def _gather() -> list[ResearchItem]:
            tasks = []
            for source in sources:
                fetcher = _fetcher_for_source(source, self._settings)
                if fetcher is not None:
                    tasks.append(fetcher.fetch(topic.title, topic.lookback_days))
            if not tasks:
                return []
            results = await asyncio.gather(*tasks, return_exceptions=True)
            items: list[ResearchItem] = []
            for r in results:
                if isinstance(r, Exception):
                    logger.warning("Fetcher error (skipping): %s", r)
                elif isinstance(r, list):
                    # Stamp topic_slug (fetchers receive query_hint as topic_slug)
                    for item in r:
                        items.append(item.model_copy(update={"topic_slug": topic.slug}))
            return items

        return asyncio.run(_gather())

    def _step_dedup_filter(
        self, topic: Topic, items: list[ResearchItem]
    ) -> list[ResearchItem]:
        avoid_patterns = [re.compile(rule, re.IGNORECASE) for rule in topic.avoid if rule]
        seen_urls: set[str] = set()
        filtered: list[ResearchItem] = []

        for item in items:
            if item.canonical_url in seen_urls:
                continue
            if self._memory.is_seen(topic.slug, item.canonical_url):
                continue
            if any(p.search(item.title) or p.search(item.summary) for p in avoid_patterns):
                logger.debug("Filtered by avoid rule: %s", item.title[:60])
                continue
            seen_urls.add(item.canonical_url)
            filtered.append(item)

        return filtered

    def _step_score(
        self,
        topic: Topic,
        items: list[ResearchItem],
        authority_map: dict[str, float],
        seen_texts: list[str],
        llm: OllamaClient,
    ) -> list[ResearchItem]:
        scored: list[ResearchItem] = []
        for item in items:
            source_authority = authority_map.get(item.source_domain, 0.5)
            try:
                scored.append(
                    compute_composite(item, topic, source_authority, seen_texts, llm)
                )
            except Exception as exc:
                logger.warning("Scoring failed for '%s': %s", item.title[:60], exc)
                scored.append(item)
        return scored

    def _step_synthesise(
        self,
        topic: Topic,
        items: list[ResearchItem],
        llm: AnthropicClient,
        budget: BudgetGuard,
    ) -> list[ResearchItem]:
        synthesised: list[ResearchItem] = []
        for item in items:
            # Rough token estimate: prompt ~800 + response ~300
            estimated_tokens = 1100
            try:
                budget.consume_haiku_tokens(estimated_tokens)
            except BudgetExceeded:
                logger.warning("Haiku token cap reached; skipping synthesis for remaining items")
                synthesised.append(item)
                continue

            text = synthesise(item, topic, llm)
            synthesised.append(item.model_copy(update={"synthesis": text or None}))
        return synthesised

    def _write_run_log(
        self,
        run_id: str,
        topic: Topic,
        started_at: datetime,
        finished_at: datetime,
        status: str,
        items_considered: int,
        items_shortlisted: int,
        shortlisted: list[ResearchItem],
        haiku: AnthropicClient,
        error: str | None,
    ) -> Path | None:
        log_dir = Path("runs") / topic.slug
        log_dir.mkdir(parents=True, exist_ok=True)
        ts = started_at.strftime("%Y-%m-%dT%H-%M-%S")
        path = log_dir / f"{ts}.json"
        payload = {
            "run_id": run_id,
            "topic_slug": topic.slug,
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "status": status,
            "items_considered": items_considered,
            "items_shortlisted": items_shortlisted,
            "error": error,
            "llm_calls": {"anthropic": {"haiku": haiku.total_tokens}},
            "items": [
                {
                    "title": i.title,
                    "url": str(i.url),
                    "composite_score": i.composite_score,
                    "scores": i.scores,
                }
                for i in shortlisted
            ],
        }
        try:
            path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError as exc:
            logger.error("Failed to write run log: %s", exc)
            return None
        return path


def _fetcher_for_source(source: Source, settings: Settings) -> object | None:
    """Return the appropriate fetcher for a vetted source."""
    domain = source.domain

    if "arxiv.org" in domain:
        return ArxivFetcher()
    if "github.com" in domain:
        token = settings.github_token.get_secret_value() if settings.github_token else None
        return GitHubFetcher(token=token)
    if "ycombinator.com" in domain or "hackernews" in domain:
        return HackerNewsFetcher()
    if "reddit.com" in domain:
        client_id = settings.reddit_client_id
        secret = settings.reddit_client_secret
        return RedditFetcher(
            client_id=client_id,
            client_secret=secret.get_secret_value() if secret else None,
        )
    if source.fetch_method == "rss" and source.fetch_endpoint:
        return RssFetcher(source.fetch_endpoint)
    if source.fetch_method == "scrape" and source.fetch_endpoint:
        return HtmlFetcher(source.fetch_endpoint)

    logger.debug("No fetcher found for domain %s (method=%s)", domain, source.fetch_method)
    return None
