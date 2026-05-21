from __future__ import annotations

import fcntl
from datetime import UTC, datetime
from pathlib import Path

from croniter import croniter

from .config import get_settings
from .exceptions import BudgetExceeded
from .logging_config import configure_logging, get_logger
from .memory import Memory
from .models import Topic
from .topic_loader import load_all_topics

logger = get_logger(__name__)

_LOCK_FILE = Path("researchops.lock")


def _is_due(topic: Topic, memory: Memory, now: datetime) -> bool:
    """True if the topic's next scheduled time is at or before now."""
    last_success = memory.last_success(topic.slug)
    # If never run, it's due immediately
    if last_success is None:
        return True
    try:
        cron = croniter(topic.schedule, last_success)
        next_due: datetime = cron.get_next(datetime)
        return next_due <= now
    except Exception as exc:
        logger.error("Bad cron expression '%s' for topic %s: %s", topic.schedule, topic.slug, exc)
        return False


def dispatch() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    settings.check_ollama_reachable()

    # Acquire file lock — one dispatcher at a time
    lock_fh = _LOCK_FILE.open("w")
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        logger.info("Another dispatcher is running; exiting.")
        lock_fh.close()
        return

    try:
        memory = Memory()
        memory.init_schema()

        now = datetime.now(tz=UTC)
        topics = load_all_topics()
        logger.info("Loaded %d topic(s)", len(topics))

        # Global daily cost ceiling check
        today_cost = memory.today_cost_pence()
        if today_cost >= settings.daily_cost_ceiling_pence:
            logger.warning(
                "Daily cost ceiling reached (%.1f / %d p). Skipping all topics.",
                today_cost,
                settings.daily_cost_ceiling_pence,
            )
            _send_budget_warning(settings, today_cost)
            return

        due = [t for t in topics if _is_due(t, memory, now)]
        logger.info("%d topic(s) due for this tick", len(due))

        for topic in due:
            logger.info("Running topic: %s", topic.slug)
            _run_topic(topic, memory, settings)

    finally:
        fcntl.flock(lock_fh, fcntl.LOCK_UN)
        lock_fh.close()
        if _LOCK_FILE.exists():
            _LOCK_FILE.unlink()


def _run_topic(topic: Topic, memory: Memory, settings: object) -> None:
    from .orchestrator import Orchestrator

    orch = Orchestrator(memory=memory, settings=settings)
    try:
        run_log = orch.run(topic)
        logger.info(
            "Topic %s finished: status=%s cost=%.2fp",
            topic.slug,
            run_log.status,
            run_log.cost_pence,
        )
    except BudgetExceeded as exc:
        logger.warning("Budget exceeded for topic %s: %s", topic.slug, exc)
    except Exception as exc:
        logger.error("Unexpected error running topic %s: %s", topic.slug, exc, exc_info=True)
        _send_failure_email(topic, exc, settings)


def _send_budget_warning(settings: object, today_cost: float) -> None:
    """Best-effort: send a budget ceiling warning email."""
    try:
        from .mailer import Mailer

        mailer = Mailer(settings)  # type: ignore[arg-type]
        mailer.send_plain(
            subject="ResearchOps — daily budget ceiling reached",
            body=f"Today's spend: {today_cost:.1f}p. No further runs today.",
        )
    except Exception as exc:
        logger.error("Failed to send budget warning email: %s", exc)


def _send_failure_email(topic: Topic, exc: Exception, settings: object) -> None:
    """Best-effort: send a run failure email."""
    try:
        from .mailer import Mailer

        mailer = Mailer(settings)  # type: ignore[arg-type]
        mailer.send_plain(
            subject=f"ResearchOps — run failed: {topic.slug}",
            body=(
                f"Topic: {topic.slug}\n"
                f"Error: {exc}\n"
                f"Check runs/{topic.slug}/ for the full log."
            ),
        )
    except Exception as mail_exc:
        logger.error("Failed to send failure email: %s", mail_exc)


if __name__ == "__main__":
    dispatch()
