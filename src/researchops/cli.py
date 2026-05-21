from __future__ import annotations

import sys
from datetime import UTC, datetime

import click

from .config import get_settings
from .logging_config import configure_logging, get_logger
from .memory import Memory
from .topic_loader import load_all_topics

logger = get_logger(__name__)


@click.group()
def cli() -> None:
    """ResearchOps v2 — autonomous research digest."""
    settings = get_settings()
    configure_logging(settings.log_level)


@cli.command()
@click.argument("slug", required=False)
@click.option("--all", "run_all", is_flag=True, help="Run all due topics now.")
def run(slug: str | None, run_all: bool) -> None:
    """Run one topic by SLUG, or all due topics with --all."""
    from .orchestrator import Orchestrator

    settings = get_settings()
    memory = Memory()
    memory.init_schema()
    orch = Orchestrator(memory=memory, settings=settings)

    if run_all:
        topics = load_all_topics()
        if not topics:
            click.echo("No topics found.")
            return
        for topic in topics:
            click.echo(f"Running topic: {topic.slug}")
            try:
                log = orch.run(topic)
                click.echo(f"  Done: status={log.status} cost={log.cost_pence:.2f}p")
            except Exception as exc:
                click.echo(f"  Error: {exc}", err=True)
        return

    if not slug:
        click.echo("Provide a SLUG or use --all.", err=True)
        sys.exit(1)

    topics = load_all_topics()
    match = next((t for t in topics if t.slug == slug), None)
    if not match:
        click.echo(f"Topic '{slug}' not found.", err=True)
        sys.exit(1)

    try:
        log = orch.run(match)
        click.echo(f"Done: status={log.status} cost={log.cost_pence:.2f}p")
    except Exception as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


@cli.command(name="list")
def list_topics() -> None:
    """List all topics with their next scheduled run time."""
    from croniter import croniter

    memory = Memory()
    memory.init_schema()
    topics = load_all_topics()

    if not topics:
        click.echo("No topics found in topics/.")
        return

    now = datetime.now(tz=UTC)
    rows = []
    for topic in topics:
        last = memory.last_success(topic.slug)
        try:
            cron = croniter(topic.schedule, last or now)
            next_due: datetime = cron.get_next(datetime)
            next_str = next_due.strftime("%Y-%m-%d %H:%M UTC")
        except Exception:
            next_str = "invalid schedule"
        rows.append((topic.slug, topic.schedule, next_str, topic.output_format))

    col_w = [max(len(r[i]) for r in rows + [("slug", "schedule", "next due", "format")]) for i in range(4)]
    header = f"{'SLUG':<{col_w[0]}}  {'SCHEDULE':<{col_w[1]}}  {'NEXT DUE':<{col_w[2]}}  {'FORMAT'}"
    click.echo(header)
    click.echo("-" * len(header))
    for r in rows:
        click.echo(f"{r[0]:<{col_w[0]}}  {r[1]:<{col_w[1]}}  {r[2]:<{col_w[2]}}  {r[3]}")


@cli.command()
@click.argument("slug")
def test_topic(slug: str) -> None:
    """Dry-run: fetch + score + synthesise for SLUG, but do not send email."""
    from .orchestrator import Orchestrator

    settings = get_settings()
    memory = Memory()
    memory.init_schema()
    orch = Orchestrator(memory=memory, settings=settings)

    topics = load_all_topics()
    match = next((t for t in topics if t.slug == slug), None)
    if not match:
        click.echo(f"Topic '{slug}' not found.", err=True)
        sys.exit(1)

    click.echo(f"Dry-run for topic: {slug}")
    try:
        log = orch.run(match, dry_run=True)
        click.echo(f"Done: status={log.status} items={log.items_shortlisted} cost={log.cost_pence:.2f}p")
    except Exception as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)


@cli.command()
def cost() -> None:
    """Show last-30-day cost breakdown by provider."""
    memory = Memory()
    memory.init_schema()
    breakdown = memory.cost_by_provider(days=30)
    if not breakdown:
        click.echo("No costs recorded in the last 30 days.")
        return
    total = sum(breakdown.values())
    for provider, pence in sorted(breakdown.items()):
        click.echo(f"  {provider}: {pence:.2f}p (£{pence / 100:.4f})")
    click.echo(f"  Total: {total:.2f}p (£{total / 100:.4f})")


@cli.command()
def budget() -> None:
    """Show remaining budget for today."""
    settings = get_settings()
    memory = Memory()
    memory.init_schema()
    spent = memory.today_cost_pence()
    ceiling = settings.daily_cost_ceiling_pence
    remaining = max(0.0, ceiling - spent)
    click.echo(f"Today: {spent:.2f}p spent / {ceiling}p ceiling ({remaining:.2f}p remaining)")


@cli.command()
def db_init() -> None:
    """Initialise the SQLite schema."""
    memory = Memory()
    memory.init_schema()
    click.echo("Database initialised.")


@cli.command()
def db_backup() -> None:
    """Backup researchops.db to backups/."""
    import subprocess

    result = subprocess.run(["bash", "scripts/backup-db.sh"], capture_output=True, text=True)
    if result.returncode == 0:
        click.echo("Backup complete.")
    else:
        click.echo(f"Backup failed: {result.stderr}", err=True)
        sys.exit(1)
