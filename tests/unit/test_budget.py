from __future__ import annotations

import pytest

from researchops.budget import BudgetGuard
from researchops.exceptions import BudgetExceeded


def make_guard(
    *,
    max_queries: int = 8,
    max_haiku_tokens: int = 50000,
    daily_ceiling: int = 50,
    today_spent: float = 0.0,
) -> BudgetGuard:
    return BudgetGuard(
        max_search_queries=max_queries,
        max_haiku_tokens=max_haiku_tokens,
        daily_ceiling_pence=daily_ceiling,
        today_spent_pence=today_spent,
    )


# ---------------------------------------------------------------------------
# Daily ceiling
# ---------------------------------------------------------------------------


def test_daily_ceiling_not_breached() -> None:
    guard = make_guard(daily_ceiling=50, today_spent=49.9)
    guard.check_daily_ceiling()  # should not raise


def test_daily_ceiling_exactly_met() -> None:
    guard = make_guard(daily_ceiling=50, today_spent=50.0)
    with pytest.raises(BudgetExceeded, match="Daily cost ceiling"):
        guard.check_daily_ceiling()


def test_daily_ceiling_exceeded() -> None:
    guard = make_guard(daily_ceiling=50, today_spent=60.0)
    with pytest.raises(BudgetExceeded):
        guard.check_daily_ceiling()


def test_daily_ceiling_at_zero_spent() -> None:
    guard = make_guard(daily_ceiling=50, today_spent=0.0)
    guard.check_daily_ceiling()  # should not raise


# ---------------------------------------------------------------------------
# Search query cap
# ---------------------------------------------------------------------------


def test_query_cap_basic() -> None:
    guard = make_guard(max_queries=8)
    guard.consume_query(3)
    assert guard.queries_remaining == 5


def test_query_cap_exact_limit() -> None:
    guard = make_guard(max_queries=8)
    guard.consume_query(8)
    assert guard.queries_remaining == 0


def test_query_cap_exceeded_raises() -> None:
    guard = make_guard(max_queries=8)
    with pytest.raises(BudgetExceeded, match="Search query cap"):
        guard.consume_query(9)


def test_query_cap_accumulated_excess() -> None:
    guard = make_guard(max_queries=5)
    guard.consume_query(3)
    with pytest.raises(BudgetExceeded):
        guard.consume_query(3)  # 3+3=6 > 5


def test_query_single_steps() -> None:
    guard = make_guard(max_queries=3)
    guard.consume_query()
    guard.consume_query()
    guard.consume_query()
    with pytest.raises(BudgetExceeded):
        guard.consume_query()


# ---------------------------------------------------------------------------
# Haiku token cap
# ---------------------------------------------------------------------------


def test_haiku_cap_basic() -> None:
    guard = make_guard(max_haiku_tokens=50000)
    guard.consume_haiku_tokens(10000)
    assert guard.haiku_tokens_remaining == 40000


def test_haiku_cap_exceeded_raises() -> None:
    guard = make_guard(max_haiku_tokens=50000)
    with pytest.raises(BudgetExceeded, match="Haiku token cap"):
        guard.consume_haiku_tokens(50001)


def test_haiku_cap_exactly_met() -> None:
    guard = make_guard(max_haiku_tokens=50000)
    guard.consume_haiku_tokens(50000)
    assert guard.haiku_tokens_remaining == 0


def test_haiku_cap_accumulated() -> None:
    guard = make_guard(max_haiku_tokens=1000)
    guard.consume_haiku_tokens(600)
    with pytest.raises(BudgetExceeded):
        guard.consume_haiku_tokens(500)  # 600+500 > 1000


# ---------------------------------------------------------------------------
# Daily ceiling met mid-day (daily remaining)
# ---------------------------------------------------------------------------


def test_daily_remaining_after_partial_spend() -> None:
    guard = make_guard(daily_ceiling=50, today_spent=30.0)
    assert guard.daily_remaining_pence == 20.0


def test_daily_remaining_when_ceiling_met() -> None:
    guard = make_guard(daily_ceiling=50, today_spent=55.0)
    assert guard.daily_remaining_pence == 0.0


def test_daily_remaining_zero_spend() -> None:
    guard = make_guard(daily_ceiling=50, today_spent=0.0)
    assert guard.daily_remaining_pence == 50.0
