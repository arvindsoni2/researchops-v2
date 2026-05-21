from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markdown_it import MarkdownIt

from .logging_config import get_logger
from .models import ResearchItem, RunLog, Source, Topic

logger = get_logger(__name__)

_TEMPLATES_DIR = Path("templates")

_INLINE_CSS = """
<style>
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
       max-width: 700px; margin: 0 auto; padding: 16px; color: #1a1a1a; }
h1 { color: #1a1a1a; }
h2.must-read { color: #c0392b; }
h2.worth-reading { color: #d68910; }
h2.quick-scan { color: #27ae60; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid #ddd; padding: 8px; text-align: left; }
th { background: #f5f5f5; }
code { background: #f5f5f5; padding: 2px 4px; border-radius: 3px; }
pre { background: #f5f5f5; padding: 12px; border-radius: 4px; overflow-x: auto; }
a { color: #2980b9; }
hr { border: none; border-top: 1px solid #eee; }
</style>
"""


class Renderer:
    def __init__(self, templates_dir: Path = _TEMPLATES_DIR) -> None:
        self._env = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            undefined=StrictUndefined,
            autoescape=False,
        )
        self._md = MarkdownIt()

    def render_digest(
        self,
        topic: Topic,
        items: list[ResearchItem],
        sources: list[Source],
        run_log: RunLog,
    ) -> str:
        """Render the digest as markdown (or HTML if topic requests it)."""
        template = self._env.get_template("digest.md.j2")
        markdown = template.render(
            topic=topic,
            items=items,
            sources=sources,
            run_log=run_log,
        )
        if topic.output_format == "html":
            return self._to_html(markdown)
        return markdown

    def render_failure(self, topic: Topic, run_log: RunLog) -> str:
        template = self._env.get_template("failure.txt.j2")
        return template.render(topic=topic, run_log=run_log)

    def _to_html(self, markdown: str) -> str:
        body = self._md.render(markdown)
        return f"<html><head>{_INLINE_CSS}</head><body>{body}</body></html>"

    def write_archive(self, topic: Topic, run_log: RunLog, content: str) -> Path:
        """Write digest to archive/YYYY-MM-DD/<slug>.md and return the path."""
        from datetime import date

        date_str = date.today().isoformat()
        archive_dir = Path("archive") / date_str
        archive_dir.mkdir(parents=True, exist_ok=True)
        ext = ".html" if topic.output_format == "html" else ".md"
        path = archive_dir / f"{topic.slug}{ext}"
        path.write_text(content, encoding="utf-8")
        logger.info("Archived digest to %s", path)
        return path
