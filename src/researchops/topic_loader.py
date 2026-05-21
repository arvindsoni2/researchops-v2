from __future__ import annotations

import re
from pathlib import Path

import yaml

from .exceptions import ConfigError
from .logging_config import get_logger
from .models import Topic

logger = get_logger(__name__)

_TOPICS_DIR = Path("topics")
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _parse_section(body: str, heading: str) -> list[str]:
    """Extract bullet list items under a markdown heading. Returns [] if missing."""
    lines = body.split("\n")
    in_section = False
    items: list[str] = []
    for line in lines:
        if re.match(rf"^#+\s+{re.escape(heading)}\s*$", line, re.IGNORECASE):
            in_section = True
            continue
        if in_section:
            if re.match(r"^#+\s+", line):
                break
            stripped = line.strip().lstrip("-•* ").strip()
            if stripped:
                items.append(stripped)
    return items


def _parse_section_text(body: str, heading: str) -> str:
    """Extract prose text under a markdown heading. Returns '' if missing."""
    lines = body.split("\n")
    in_section = False
    collected: list[str] = []
    for line in lines:
        if re.match(rf"^#+\s+{re.escape(heading)}\s*$", line, re.IGNORECASE):
            in_section = True
            continue
        if in_section:
            if re.match(r"^#+\s+", line):
                break
            collected.append(line)
    return "\n".join(collected).strip()


def load_topic(path: Path) -> Topic:
    raw = path.read_text(encoding="utf-8")
    m = _FRONTMATTER_RE.match(raw)
    if not m:
        raise ConfigError(f"No YAML front-matter found in {path}")

    try:
        meta = yaml.safe_load(m.group(1))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc

    if not isinstance(meta, dict):
        raise ConfigError(f"Front-matter in {path} is not a mapping")

    body = raw[m.end():]

    brief = _parse_section_text(body, "Brief")
    areas = _parse_section(body, "Areas of interest")
    avoid = _parse_section(body, "Avoid")

    try:
        topic = Topic(
            slug=meta.get("slug", path.stem),
            title=meta.get("title", path.stem),
            brief=brief,
            areas_of_interest=areas,
            avoid=avoid,
            schedule=meta.get("schedule", "0 7 * * *"),
            recipient=meta["recipient"],
            output_format=meta.get("output_format", "markdown"),
            max_items=int(meta.get("max_items", 15)),
            lookback_days=int(meta.get("lookback_days", 7)),
            ranking_weights=meta.get("ranking_weights"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError(f"Invalid topic definition in {path}: {exc}") from exc

    return topic


def load_all_topics(topics_dir: Path = _TOPICS_DIR) -> list[Topic]:
    """Load all *.md files from the topics directory (ignores *.paused)."""
    if not topics_dir.exists():
        logger.warning("Topics directory %s does not exist", topics_dir)
        return []

    topics: list[Topic] = []
    for path in sorted(topics_dir.glob("*.md")):
        if path.suffix == ".paused":
            continue
        try:
            topics.append(load_topic(path))
            logger.debug("Loaded topic: %s", path.stem)
        except ConfigError as exc:
            logger.error("Skipping malformed topic %s: %s", path, exc)

    return topics
