from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from .exceptions import LLMError
from .llm.base import LLMClient
from .logging_config import get_logger
from .models import ResearchItem, Topic

logger = get_logger(__name__)

DEFAULT_WEIGHTS: dict[str, float] = {
    "authority": 0.30,
    "engagement": 0.25,
    "recency": 0.20,
    "relevance": 0.20,
    "novelty": 0.05,
}


# ---------------------------------------------------------------------------
# Deterministic sub-scores (pure functions — 100% testable)
# ---------------------------------------------------------------------------


def score_authority(source_authority: float) -> float:
    """Map source authority [0.0–1.0] to a 0–100 score."""
    return max(0.0, min(100.0, source_authority * 100.0))


def score_engagement(engagement: dict[str, int]) -> float:
    """Compute a 0–100 engagement score from source-native signals.

    Uses whichever signal is present, in priority order.
    """
    if not engagement:
        return 0.0

    # GitHub stars
    if "stars" in engagement:
        return min(100.0, math.log(engagement["stars"] + 1) * 20)

    # HN points
    if "hn_points" in engagement:
        return min(100.0, math.log(engagement["hn_points"] + 1) * 18)

    # Reddit score
    if "reddit_score" in engagement:
        return min(100.0, math.log(max(engagement["reddit_score"], 0) + 1) * 15)

    # arXiv citation velocity — not in raw engagement but may be added later
    if "citations" in engagement:
        return min(100.0, math.log(engagement["citations"] + 1) * 25)

    return 0.0


def score_recency(published_at: datetime | None, lookback_days: int) -> float:
    """Exponential decay: 100 at age=0, 50 at age=lookback_days/2.

    Returns 0 if published_at is None (unknown publication date).
    """
    if published_at is None:
        return 0.0
    now = datetime.now(tz=UTC)
    age_days = max(0.0, (now - published_at).total_seconds() / 86400)
    half_life = lookback_days / 2.0
    return 100.0 * math.exp(-age_days / half_life)


def score_novelty(item: ResearchItem, seen_texts: list[str]) -> float:
    """Inverse cosine similarity vs. recently seen items.

    Returns 100 if seen_texts is empty (everything is novel when memory is cold).
    """
    if not seen_texts:
        return 100.0

    try:
        import numpy as np

        model = _get_embedding_model()
        target = f"{item.title} {item.summary}"
        target_vec = model.encode([target], normalize_embeddings=True)[0]
        seen_vecs = model.encode(seen_texts[:50], normalize_embeddings=True)

        similarities = seen_vecs @ target_vec
        max_sim = float(np.max(similarities))
        return 100.0 * (1.0 - max_sim)
    except Exception as exc:
        logger.warning("Novelty scoring failed, returning 50: %s", exc)
        return 50.0


_embedding_model: Any = None


def _get_embedding_model() -> Any:
    global _embedding_model
    if _embedding_model is None:
        from sentence_transformers import SentenceTransformer

        # Force CPU — avoid CUDA compatibility issues on machines with older GPUs
        _embedding_model = SentenceTransformer("all-MiniLM-L6-v2", device="cpu")
    return _embedding_model


# ---------------------------------------------------------------------------
# LLM-judged sub-score (only relevance hits the model)
# ---------------------------------------------------------------------------

_RELEVANCE_SCHEMA = {
    "type": "object",
    "properties": {
        "relevance": {"type": "number", "minimum": 0, "maximum": 100},
        "rationale": {"type": "string"},
    },
    "required": ["relevance", "rationale"],
}


def score_relevance(item: ResearchItem, topic: Topic, llm: LLMClient) -> float:
    """Ask the local LLM to judge relevance against the topic brief.

    Returns 0.0 on LLM failure (logged as warning; run continues).
    """
    areas_str = "\n".join(f"- {a}" for a in topic.areas_of_interest)
    avoid_str = "\n".join(f"- {a}" for a in topic.avoid) if topic.avoid else "None"

    prompt = (
        f"Rate the relevance of this research item to the brief below.\n\n"
        f"**Brief:** {topic.brief[:300]}\n\n"
        f"**Areas of interest:**\n{areas_str}\n\n"
        f"**Avoid:**\n{avoid_str}\n\n"
        f"**Item title:** {item.title}\n"
        f"**Summary:** {item.summary[:300]}\n\n"
        f"Return relevance as an integer 0–100 and a one-sentence rationale."
    )
    try:
        result = llm.complete(prompt, schema=_RELEVANCE_SCHEMA)
        if isinstance(result, dict):
            return float(result.get("relevance", 0))
        return 0.0
    except LLMError as exc:
        logger.warning("Relevance scoring failed for '%s': %s", item.title[:60], exc)
        return 0.0


# ---------------------------------------------------------------------------
# Composite scorer
# ---------------------------------------------------------------------------


def compute_composite(
    item: ResearchItem,
    topic: Topic,
    source_authority: float,
    seen_texts: list[str],
    llm: LLMClient,
) -> ResearchItem:
    """Compute all five sub-scores and the composite; return updated item."""
    weights = topic.ranking_weights or DEFAULT_WEIGHTS

    auth = score_authority(source_authority)
    eng = score_engagement(item.engagement)
    rec = score_recency(item.published_at, topic.lookback_days)
    rel = score_relevance(item, topic, llm)
    nov = score_novelty(item, seen_texts)

    scores = {
        "authority": auth,
        "engagement": eng,
        "recency": rec,
        "relevance": rel,
        "novelty": nov,
    }

    composite = sum(weights.get(k, 0.0) * v for k, v in scores.items())

    return item.model_copy(update={"scores": scores, "composite_score": composite})
