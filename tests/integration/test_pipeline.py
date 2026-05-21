from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from researchops.memory import Memory
from researchops.models import ResearchItem, Source, Topic
from researchops.orchestrator import Orchestrator

# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------


class MockSettings:
    ollama_host = "http://localhost:11434"
    ollama_model = "qwen3.5:4b-instruct-q4_K_M"
    anthropic_model = "claude-haiku-4-5-20251001"
    max_search_queries_per_run = 8
    max_haiku_tokens_per_run = 50000
    daily_cost_ceiling_pence = 50
    github_token = None
    reddit_client_id = None
    reddit_client_secret = None
    smtp_host = "smtp.gmail.com"
    smtp_port = 465
    gmail_address = "test@gmail.com"

    class _Secret:
        def get_secret_value(self) -> str:
            return "fake-key"

    anthropic_api_key = _Secret()
    gmail_app_password = _Secret()


def make_source(domain: str = "arxiv.org", authority: float = 0.9) -> Source:
    now = datetime.now(tz=UTC)
    return Source(
        domain=domain,
        authority=authority,
        primary_content="paper",
        fetch_method="api",
        fetch_endpoint=None,
        vetted_at=now,
        valid_until=now + timedelta(hours=24),
    )


def make_item(title: str = "Test Item", score: float = 0.0) -> ResearchItem:
    now = datetime.now(tz=UTC)
    return ResearchItem(
        item_id=uuid4(),
        topic_slug="test-topic",
        url="https://arxiv.org/abs/2505.test",
        canonical_url="https://arxiv.org/abs/2505.test",
        title=title,
        summary="A test research item.",
        published_at=now - timedelta(days=1),
        fetched_at=now,
        source_domain="arxiv.org",
        raw_content_excerpt="Full content here.",
        engagement={},
        composite_score=score,
        scores={
            "authority": 90,
            "engagement": 0,
            "recency": 80,
            "relevance": 70,
            "novelty": 50,
        },
    )


def make_topic() -> Topic:
    return Topic(
        slug="test-topic",
        title="Test Topic",
        brief="Test research brief.",
        areas_of_interest=["AI", "ML"],
        avoid=[],
        schedule="0 7 * * *",
        recipient="test@example.com",
        max_items=3,
        lookback_days=7,
    )


# ---------------------------------------------------------------------------
# Full pipeline integration test with all external calls mocked
# ---------------------------------------------------------------------------


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test.db"


@pytest.fixture
def memory(db_path: Path) -> Memory:
    m = Memory(db_path)
    m.init_schema()
    return m


def test_orchestrator_dry_run_succeeds(tmp_path: Path, memory: Memory) -> None:
    """Full pipeline dry-run with mocked LLMs and SMTP."""
    topic = make_topic()
    settings = MockSettings()
    sources = [make_source()]
    items = [make_item("Test paper 1", score=85.0), make_item("Test paper 2", score=65.0)]

    with (
        patch("researchops.orchestrator.discover_sources", return_value=sources),
        patch.object(Memory, "get_cached_sources", return_value=sources),
        patch("researchops.orchestrator.Orchestrator._step_collect", return_value=items),
        patch("researchops.orchestrator.Orchestrator._step_dedup_filter", return_value=items),
        patch("researchops.orchestrator.Orchestrator._step_score", return_value=items),
        patch("researchops.orchestrator.Orchestrator._step_synthesise", return_value=items),
        patch("researchops.orchestrator.Renderer.write_archive", return_value=tmp_path / "out.md"),
        patch("researchops.orchestrator.OllamaClient"),
        patch("researchops.orchestrator.AnthropicClient") as mock_haiku_cls,
    ):
        mock_haiku = MagicMock()
        mock_haiku.total_tokens = {"input_tokens": 100, "output_tokens": 50}
        mock_haiku_cls.return_value = mock_haiku

        orch = Orchestrator(memory=memory, settings=settings)  # type: ignore[arg-type]
        log = orch.run(topic, dry_run=True)

    assert log.status == "success"
    assert log.topic_slug == "test-topic"
    assert log.items_shortlisted <= 3


def test_orchestrator_partial_on_budget_exceeded(tmp_path: Path, memory: Memory) -> None:
    """Status=partial when BudgetExceeded is raised."""
    from researchops.exceptions import BudgetExceeded

    topic = make_topic()
    settings = MockSettings()

    with (
        patch.object(Memory, "today_cost_pence", return_value=60.0),  # over ceiling
        patch("researchops.orchestrator.OllamaClient"),
        patch("researchops.orchestrator.AnthropicClient") as mock_haiku_cls,
    ):
        mock_haiku = MagicMock()
        mock_haiku.total_tokens = {"input_tokens": 0, "output_tokens": 0}
        mock_haiku_cls.return_value = mock_haiku

        orch = Orchestrator(memory=memory, settings=settings)  # type: ignore[arg-type]
        with pytest.raises(BudgetExceeded):
            orch.run(topic, dry_run=True)


def test_run_log_written_to_db(tmp_path: Path, memory: Memory) -> None:
    """Record_run stores data we can retrieve via last_success."""
    topic = make_topic()
    settings = MockSettings()
    sources = [make_source()]
    items = [make_item("Item A", score=90.0)]

    with (
        patch.object(Memory, "get_cached_sources", return_value=sources),
        patch("researchops.orchestrator.Orchestrator._step_discover", return_value=sources),
        patch("researchops.orchestrator.Orchestrator._step_collect", return_value=items),
        patch("researchops.orchestrator.Orchestrator._step_dedup_filter", return_value=items),
        patch("researchops.orchestrator.Orchestrator._step_score", return_value=items),
        patch("researchops.orchestrator.Orchestrator._step_synthesise", return_value=items),
        patch("researchops.orchestrator.Renderer.write_archive", return_value=tmp_path / "out.md"),
        patch("researchops.orchestrator.OllamaClient"),
        patch("researchops.orchestrator.AnthropicClient") as mock_haiku_cls,
    ):
        mock_haiku = MagicMock()
        mock_haiku.total_tokens = {"input_tokens": 10, "output_tokens": 5}
        mock_haiku_cls.return_value = mock_haiku

        orch = Orchestrator(memory=memory, settings=settings)  # type: ignore[arg-type]
        orch.run(topic, dry_run=True)

    last = memory.last_success(topic.slug)
    assert last is not None
