from __future__ import annotations

from .exceptions import BudgetExceeded
from .logging_config import get_logger

logger = get_logger(__name__)


class BudgetGuard:
    """Enforces per-run and per-day cost and query caps.

    All three caps are hard: exceeding any one raises BudgetExceeded.
    The orchestrator catches that and records status='partial'.
    """

    def __init__(
        self,
        max_search_queries: int,
        max_haiku_tokens: int,
        daily_ceiling_pence: int,
        today_spent_pence: float,
    ) -> None:
        self._max_queries = max_search_queries
        self._max_haiku_tokens = max_haiku_tokens
        self._daily_ceiling = daily_ceiling_pence
        self._today_spent = today_spent_pence

        self._queries_used = 0
        self._haiku_tokens_used = 0

    # --- daily ceiling (checked before any run starts) ---

    def check_daily_ceiling(self) -> None:
        """Raise BudgetExceeded if the daily ceiling is already met."""
        if self._today_spent >= self._daily_ceiling:
            raise BudgetExceeded(
                f"Daily cost ceiling reached: {self._today_spent:.1f}p / {self._daily_ceiling}p"
            )

    # --- per-run search query cap ---

    def consume_query(self, count: int = 1) -> None:
        """Record query consumption; raise if cap would be exceeded."""
        if self._queries_used + count > self._max_queries:
            raise BudgetExceeded(
                f"Search query cap reached: {self._queries_used} / {self._max_queries}"
            )
        self._queries_used += count
        logger.debug("Queries used: %d / %d", self._queries_used, self._max_queries)

    # --- per-run Haiku token cap ---

    def consume_haiku_tokens(self, tokens: int) -> None:
        """Record Haiku token consumption; raise if cap would be exceeded."""
        if self._haiku_tokens_used + tokens > self._max_haiku_tokens:
            raise BudgetExceeded(
                f"Haiku token cap reached: {self._haiku_tokens_used} / {self._max_haiku_tokens}"
            )
        self._haiku_tokens_used += tokens
        logger.debug(
            "Haiku tokens used: %d / %d", self._haiku_tokens_used, self._max_haiku_tokens
        )

    # --- state accessors ---

    @property
    def queries_remaining(self) -> int:
        return max(0, self._max_queries - self._queries_used)

    @property
    def haiku_tokens_remaining(self) -> int:
        return max(0, self._max_haiku_tokens - self._haiku_tokens_used)

    @property
    def daily_remaining_pence(self) -> float:
        return max(0.0, self._daily_ceiling - self._today_spent)
