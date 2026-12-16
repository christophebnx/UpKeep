"""Food log timing on one year of simulated entries (roadmap N3 "Done when"): the day view through
the TestClient (paired device, every middleware), median of 30 requests under 1 s; the range
totals of the 365 days (headroom for E1 and G1), median of 10 calls under 1 s. Like the other
performance tests it runs in the default parallel invocation, so only the median is asserted.
To time it alone: `uv run pytest -q tests/integration/test_food_log_performance.py`."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.food_log import COMPLETED, DAYS, build

from upkeep.services import food_log

USER = 1
DAY_ROUNDS = 30
RANGE_ROUNDS = 10
MEDIAN_LIMIT_S = 1.0
PAGE = {"accept": "text/html"}


def median_of(call: Callable[[], None], rounds: int) -> float:
    call()  # untimed: templates compiled, caches warm
    timings = []
    for _ in range(rounds):
        started = time.perf_counter()
        call()
        timings.append(time.perf_counter() - started)
    return statistics.median(timings)


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_day_view_and_range_totals_medians_below_one_second(
    client: TestClient, migrated_engine: Engine
) -> None:
    year = build(migrated_engine)
    assert year.entries >= 4000 and 0.9 * year.entries < year.live < year.entries
    days = [year.last - timedelta(days=offset) for offset in range(0, DAYS, 7)]
    state = {"index": 0}

    def day_view() -> None:
        day = days[state["index"] % len(days)]
        state["index"] += 1
        response = client.get(f"/nutrition/{day.isoformat()}", headers=PAGE)
        assert response.status_code == 200 and "kcal" in response.text

    median = median_of(day_view, DAY_ROUNDS)
    print(f"day view median {median * 1000:.1f} ms")
    assert median < MEDIAN_LIMIT_S, f"day view: median {median * 1000:.1f} ms"

    def totals() -> None:
        found = food_log.day_totals(migrated_engine, USER, year.first, year.last)
        assert len(found) == DAYS and sum(t.complete for t in found.values()) == COMPLETED

    median = median_of(totals, RANGE_ROUNDS)
    print(f"day_totals over {DAYS} days median {median * 1000:.1f} ms")
    assert median < MEDIAN_LIMIT_S, f"day_totals: median {median * 1000:.1f} ms"
