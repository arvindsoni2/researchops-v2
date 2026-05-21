from __future__ import annotations

from .exceptions import LLMError
from .llm.base import LLMClient
from .logging_config import get_logger
from .models import ResearchItem, Topic

logger = get_logger(__name__)

_SYNTHESIS_PROMPT = """\
You are a research assistant writing a digest for a technical reader.

STRICT RULES:
- Use ONLY the context provided below. Do not add facts from outside this context.
- Output exactly two short paragraphs in markdown.
- Paragraph 1: What changed or what this item shows.
- Paragraph 2: Why it is getting attention / why it matters.
- Do not mention "the context" or "the provided text" — write directly.
- No bullet points. No headers. Plain paragraphs only.

TOPIC BRIEF:
{brief}

ITEM TITLE:
{title}

ITEM CONTEXT:
{excerpt}
"""


def synthesise(item: ResearchItem, topic: Topic, llm: LLMClient) -> str:
    """Produce a two-paragraph "what changed / why it matters" synthesis.

    Uses the item's own raw_content_excerpt — never asks the LLM to add facts.
    Returns an empty string on failure (logged; orchestrator continues).
    """
    prompt = _SYNTHESIS_PROMPT.format(
        brief=topic.brief[:300],
        title=item.title,
        excerpt=item.raw_content_excerpt[:3000],
    )
    try:
        result = llm.complete(prompt)
        return str(result).strip()
    except LLMError as exc:
        logger.warning("Synthesis failed for '%s': %s", item.title[:60], exc)
        return ""
