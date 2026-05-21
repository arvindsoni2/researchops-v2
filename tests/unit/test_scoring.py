from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from researchops.models import ResearchItem, Topic
from researchops.scoring import (
    score_authority,
    score_engagement,
    score_novelty,
    score_recency,
    score_relevance,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_item(**kwargs: Any) -> ResearchItem:
    defaults: dict[str, Any] = {
        "item_id": uuid4(),
        "topic_slug": "test",
        "url": "https://example.com/item",
        "canonical_url": "https://example.com/item",
        "title": "Test Item",
        "summary": "A test summary.",
        "published_at": datetime.now(tz=UTC),
        "fetched_at": datetime.now(tz=UTC),
        "source_domain": "example.com",
        "raw_content_excerpt": "Raw content.",
        "engagement": {},
    }
    defaults.update(kwargs)
    return ResearchItem(**defaults)


def make_topic(**kwargs: Any) -> Topic:
    defaults: dict[str, Any] = {
        "slug": "test",
        "title": "Test Topic",
        "brief": "Test brief.",
        "areas_of_interest": ["AI"],
        "avoid": [],
        "schedule": "0 7 * * *",
        "recipient": "test@example.com",
    }
    defaults.update(kwargs)
    return Topic(**defaults)


# ---------------------------------------------------------------------------
# score_authority
# ---------------------------------------------------------------------------


def test_authority_full() -> None:
    assert score_authority(1.0) == 100.0


def test_authority_zero() -> None:
    assert score_authority(0.0) == 0.0


def test_authority_midpoint() -> None:
    assert score_authority(0.5) == 50.0


def test_authority_clamps_above_one() -> None:
    assert score_authority(1.5) == 100.0


def test_authority_clamps_below_zero() -> None:
    assert score_authority(-0.1) == 0.0


# ---------------------------------------------------------------------------
# score_engagement
# ---------------------------------------------------------------------------


def test_engagement_empty() -> None:
    assert score_engagement({}) == 0.0


def test_engagement_stars() -> None:
    # log(1000 + 1) * 20 ≈ 138, clamped to 100
    result = score_engagement({"stars": 1000})
    assert result == 100.0


def test_engagement_small_stars() -> None:
    # log(10 + 1) * 20 ≈ 47.9
    result = score_engagement({"stars": 10})
    assert 40.0 < result < 55.0


def test_engagement_zero_stars() -> None:
    result = score_engagement({"stars": 0})
    assert result == 0.0


def test_engagement_hn_points() -> None:
    result = score_engagement({"hn_points": 100})
    assert 0.0 < result <= 100.0


def test_engagement_reddit_score() -> None:
    result = score_engagement({"reddit_score": 50})
    assert 0.0 < result <= 100.0


def test_engagement_reddit_negative_score() -> None:
    result = score_engagement({"reddit_score": -5})
    assert result == 0.0


def test_engagement_stars_takes_priority() -> None:
    # stars key present — should use stars formula
    result_stars = score_engagement({"stars": 100})
    result_both = score_engagement({"stars": 100, "hn_points": 999})
    assert result_stars == result_both


# ---------------------------------------------------------------------------
# score_recency
# ---------------------------------------------------------------------------


def test_recency_just_published() -> None:
    now = datetime.now(tz=UTC)
    result = score_recency(now, lookback_days=7)
    assert result > 95.0  # near 100 at age ≈ 0


def test_recency_at_half_lookback() -> None:
    # At half-life, score should be exactly 50 (exp(-1) * 100 ≈ 36.8 at half-life)
    # Our formula: 100 * exp(-age / (lookback/2)) => at age = lookback/2, score = 100*exp(-1)
    lookback = 7
    half = lookback / 2
    pub = datetime.now(tz=UTC) - timedelta(days=half)
    result = score_recency(pub, lookback_days=lookback)
    expected = 100.0 * math.exp(-1.0)
    assert abs(result - expected) < 1.0


def test_recency_very_old() -> None:
    old = datetime.now(tz=UTC) - timedelta(days=30)
    result = score_recency(old, lookback_days=7)
    assert result < 5.0


def test_recency_none_published() -> None:
    assert score_recency(None, lookback_days=7) == 0.0


def test_recency_lookback_zero_like() -> None:
    # lookback_days=1 → half_life=0.5 → very rapid decay
    recent = datetime.now(tz=UTC) - timedelta(hours=6)
    result = score_recency(recent, lookback_days=1)
    assert 0.0 < result < 100.0


# ---------------------------------------------------------------------------
# score_novelty
# ---------------------------------------------------------------------------


def test_novelty_empty_memory() -> None:
    item = make_item()
    result = score_novelty(item, seen_texts=[])
    assert result == 100.0


def test_novelty_identical_to_seen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock the embedding model to test the novelty formula directly."""
    import numpy as np

    import researchops.scoring as scoring_module

    class _MockModel:
        def encode(self, texts: list[str], normalize_embeddings: bool = True) -> Any:
            # Return identical vectors to simulate maximum similarity
            return np.ones((len(texts), 4), dtype=np.float32) / 2.0

    monkeypatch.setattr(scoring_module, "_embedding_model", _MockModel())

    item = make_item(title="Exact same title", summary="Exact same summary.")
    seen = ["Exact same title Exact same summary."]
    result = score_novelty(item, seen_texts=seen)
    # Identical vectors → cosine similarity = 1.0 → novelty = 0
    assert result < 5.0


def test_novelty_unrelated(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock embedding model to test the low-similarity (high novelty) path."""
    import numpy as np

    import researchops.scoring as scoring_module

    call_count = 0

    class _MockModel:
        def encode(self, texts: list[str], normalize_embeddings: bool = True) -> Any:
            nonlocal call_count
            call_count += 1
            arr = np.zeros((len(texts), 4), dtype=np.float32)
            if call_count == 1:
                # Target vector: [1, 0, 0, 0]
                arr[0] = [1.0, 0.0, 0.0, 0.0]
            else:
                # Seen vector: [0, 1, 0, 0] — orthogonal → similarity = 0
                arr[0] = [0.0, 1.0, 0.0, 0.0]
            return arr

    monkeypatch.setattr(scoring_module, "_embedding_model", _MockModel())

    item = make_item(title="Quantum computing breakthroughs", summary="Superconducting qubits.")
    seen = ["UK government digital transformation policy 2026"]
    result = score_novelty(item, seen_texts=seen)
    # Orthogonal vectors → similarity = 0 → novelty = 100
    assert result > 90.0


# ---------------------------------------------------------------------------
# score_relevance (mocked LLM)
# ---------------------------------------------------------------------------


class MockLLM:
    def __init__(self, relevance: int = 75) -> None:
        self._relevance = relevance

    def complete(self, prompt: str, schema: dict | None = None) -> dict | str:
        if schema:
            return {"relevance": self._relevance, "rationale": "mock"}
        return "mock response"


def test_relevance_with_mock_llm() -> None:
    item = make_item()
    topic = make_topic()
    llm = MockLLM(relevance=80)
    result = score_relevance(item, topic, llm)
    assert result == 80.0


def test_relevance_zero_on_llm_error() -> None:
    from researchops.exceptions import LLMError

    class FailingLLM:
        def complete(self, prompt: str, schema: dict | None = None) -> dict | str:
            raise LLMError("mock failure")

    item = make_item()
    topic = make_topic()
    result = score_relevance(item, topic, FailingLLM())
    assert result == 0.0


def test_relevance_handles_non_dict_response() -> None:
    class StringLLM:
        def complete(self, prompt: str, schema: dict | None = None) -> dict | str:
            return "not a dict"

    item = make_item()
    topic = make_topic()
    result = score_relevance(item, topic, StringLLM())
    assert result == 0.0
