"""Food log timing on one year of simulated entries (roadmap N3 "Done when"): the day view through
the TestClient (paired device, every middleware), median of 30 requests under 1 s, with a plan over
the year (the default plan) overlapped by quarterly plans (N5: the select and eight bars, the
other plans also asked with `?plan=`) and seven exclusions (N4); the range totals of the 365
days (headroom for E1 and G1),
median of 10 calls under 1 s. Like the other performance tests it runs in the default parallel
invocation, so only the median is asserted.
To time it alone: `uv run pytest -q tests/integration/test_food_log_performance.py`."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from datetime import timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.food_log import COMPLETED, DAYS, build

from upkeep.services import food_log
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.timing

TEXT = load_catalog(CATALOG).text
USER = 1
DAY_ROUNDS = 30
RANGE_ROUNDS = 10
MEDIAN_LIMIT_S = 1.0
STAMP = "2026-11-03T18:04:05Z"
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
    every = {
        "energy": 2200, "protein": 120_000, "carbohydrate": 250_000, "sugars": 50_000, "fat": 70_000,
        "saturated_fat": 20_000, "fibre": 30_000, "salt": 6_000,
    }  # fmt: skip
    with migrated_engine.begin() as connection:  # N4, N5: overlapping plans and exclusions
        connection.execute(
            sa.insert(schema.nutrition_plan).values(
                user_id=USER, start_date=year.first.isoformat(), created_at=STAMP, is_default=True, **every
            )
        )
        quarters = [
            {"user_id": USER, "start_date": (year.first + timedelta(days=91 * n)).isoformat(),
             "end_date": (year.first + timedelta(days=91 * n + 90)).isoformat(), "created_at": STAMP,
             "name": f"T{n}", **every}
            for n in range(1, 5)
        ]  # fmt: skip
        connection.execute(sa.insert(schema.nutrition_plan), quarters)
        first_food = connection.execute(sa.select(sa.func.min(schema.food.c.id))).scalar_one()
        base = {"user_id": USER, "food_id": None, "term": None, "created_at": STAMP}
        connection.execute(
            sa.insert(schema.food_exclusion),
            [
                {**base, "food_id": first_food, "kind": "refused"},
                *({**base, "term": f"aliment {n}", "kind": "limited"} for n in (3, 17, 42, 99, 123)),
                {**base, "term": "recette 4", "kind": "refused"},
            ],
        )
    days = [year.last - timedelta(days=offset) for offset in range(0, DAYS, 7)]
    state = {"index": 0}
    tagged: list[bool] = []

    def day_view() -> None:
        day = days[state["index"] % len(days)]
        state["index"] += 1
        query = f"?plan={2 + state['index'] % 4}" if state["index"] % 2 else ""
        response = client.get(f"/nutrition/{day.isoformat()}{query}", headers=PAGE)
        assert response.status_code == 200 and "kcal" in response.text
        assert 'id="jour-plan"' in response.text and "2" in response.text  # the plan panel is rendered
        assert response.text.count("plan-bar__fill ") >= 8
        tagged.append(
            TEXT("exclusion_kind.refused") in response.text or TEXT("exclusion_kind.limited") in response.text
        )

    median = median_of(day_view, DAY_ROUNDS)
    assert any(tagged)  # the exclusions are really evaluated on the measured days
    print(f"day view median {median * 1000:.1f} ms")
    assert median < MEDIAN_LIMIT_S, f"day view: median {median * 1000:.1f} ms"

    def totals() -> None:
        found = food_log.day_totals(migrated_engine, USER, year.first, year.last)
        assert len(found) == DAYS and sum(t.complete for t in found.values()) == COMPLETED

    median = median_of(totals, RANGE_ROUNDS)
    print(f"day_totals over {DAYS} days median {median * 1000:.1f} ms")
    assert median < MEDIAN_LIMIT_S, f"day_totals: median {median * 1000:.1f} ms"
