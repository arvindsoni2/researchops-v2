from __future__ import annotations

from pathlib import Path

import pytest

from researchops.exceptions import ConfigError
from researchops.topic_loader import load_all_topics, load_topic

VALID_TOPIC = """\
---
slug: test-topic
title: Test Topic
schedule: "0 7 * * *"
recipient: test@example.com
output_format: markdown
max_items: 10
lookback_days: 7
---

# Brief

This is the brief for the test topic.

# Areas of interest

- Machine learning
- Transformers
- Reinforcement learning

# Avoid

- Tutorial content
- Beginner guides
"""

MINIMAL_TOPIC = """\
---
slug: minimal
title: Minimal Topic
schedule: "0 8 * * 1"
recipient: user@example.com
---

# Brief

Minimal brief.
"""

NO_BRIEF_TOPIC = """\
---
slug: no-brief
title: No Brief Topic
schedule: "0 9 * * *"
recipient: user@example.com
---

# Areas of interest

- Python
"""

MISSING_RECIPIENT = """\
---
slug: broken
title: Broken Topic
schedule: "0 7 * * *"
---

# Brief

No recipient here.
"""

NO_FRONTMATTER = """\
Just a markdown file with no YAML front-matter.

# Brief

Some content.
"""

MALFORMED_YAML = """\
---
slug: broken
title: [not valid yaml here
---

# Brief

Stuff.
"""


@pytest.fixture
def topic_dir(tmp_path: Path) -> Path:
    return tmp_path / "topics"


def write_topic(topic_dir: Path, name: str, content: str) -> Path:
    topic_dir.mkdir(exist_ok=True)
    p = topic_dir / name
    p.write_text(content, encoding="utf-8")
    return p


def test_valid_topic_loads(topic_dir: Path) -> None:
    path = write_topic(topic_dir, "test-topic.md", VALID_TOPIC)
    topic = load_topic(path)
    assert topic.slug == "test-topic"
    assert topic.title == "Test Topic"
    assert topic.schedule == "0 7 * * *"
    assert topic.max_items == 10
    assert topic.lookback_days == 7
    assert "Machine learning" in topic.areas_of_interest
    assert "Tutorial content" in topic.avoid
    assert "brief for the test topic" in topic.brief


def test_minimal_topic_loads(topic_dir: Path) -> None:
    path = write_topic(topic_dir, "minimal.md", MINIMAL_TOPIC)
    topic = load_topic(path)
    assert topic.slug == "minimal"
    assert topic.areas_of_interest == []
    assert topic.avoid == []


def test_topic_without_avoid_section(topic_dir: Path) -> None:
    path = write_topic(topic_dir, "no-brief.md", NO_BRIEF_TOPIC)
    topic = load_topic(path)
    assert "Python" in topic.areas_of_interest
    assert topic.avoid == []


def test_missing_recipient_raises(topic_dir: Path) -> None:
    path = write_topic(topic_dir, "broken.md", MISSING_RECIPIENT)
    with pytest.raises(ConfigError):
        load_topic(path)


def test_no_frontmatter_raises(topic_dir: Path) -> None:
    path = write_topic(topic_dir, "nofm.md", NO_FRONTMATTER)
    with pytest.raises(ConfigError, match="front-matter"):
        load_topic(path)


def test_malformed_yaml_raises(topic_dir: Path) -> None:
    path = write_topic(topic_dir, "bad-yaml.md", MALFORMED_YAML)
    with pytest.raises(ConfigError, match="Invalid YAML"):
        load_topic(path)


def test_load_all_skips_paused(topic_dir: Path) -> None:
    write_topic(topic_dir, "active.md", VALID_TOPIC)
    # Create a .paused file — should be ignored
    paused = topic_dir / "paused.md.paused"
    paused.write_text(VALID_TOPIC)
    topics = load_all_topics(topic_dir)
    assert len(topics) == 1
    assert topics[0].slug == "test-topic"


def test_load_all_skips_malformed(topic_dir: Path) -> None:
    write_topic(topic_dir, "valid.md", VALID_TOPIC)
    write_topic(topic_dir, "broken.md", MISSING_RECIPIENT)
    topics = load_all_topics(topic_dir)
    assert len(topics) == 1


def test_load_all_empty_dir(tmp_path: Path) -> None:
    empty = tmp_path / "empty_topics"
    empty.mkdir()
    topics = load_all_topics(empty)
    assert topics == []


def test_load_all_missing_dir(tmp_path: Path) -> None:
    missing = tmp_path / "nonexistent"
    topics = load_all_topics(missing)
    assert topics == []


def test_topic_defaults(topic_dir: Path) -> None:
    path = write_topic(topic_dir, "minimal.md", MINIMAL_TOPIC)
    topic = load_topic(path)
    assert topic.output_format == "markdown"
    assert topic.max_items == 15
    assert topic.lookback_days == 7
    assert topic.ranking_weights is None
