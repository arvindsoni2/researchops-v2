from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..models import ResearchItem


@runtime_checkable
class Fetcher(Protocol):
    """Protocol for all source fetchers.

    New source types are added by implementing this protocol — no other changes needed.
    """

    async def fetch(self, query_hint: str, lookback_days: int) -> list[ResearchItem]:
        """Fetch items relevant to query_hint from the last lookback_days days.

        Must return a list of ResearchItem. May return [] on error (log, don't raise).
        """
        ...
