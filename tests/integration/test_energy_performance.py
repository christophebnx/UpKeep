"""Energy timing on one simulated year (E1 test plan): about 150 sessions, a weekly weight and a
plan. `days_energy` over 365 days (G1's need) and the day view with its energy panel, median under
1 s each. Like the other performance tests it runs in the default parallel invocation, so only
the median is asserted. To time it alone: `uv run pytest -q tests/integration/test_energy_performance.py`."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from datetime import date, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import energy
from upkeep.storage import schema

pytestmark = pytest.mark.timing

USER = 1
STAMP = "2026-11-03T18:04:05Z"
LAST = date(2026, 11, 3)
DAYS = 365
SESSIONS = 150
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


def _build(engine: Engine) -> date:
    first = LAST - timedelta(days=DAYS - 1)
    with engine.begin() as connection:
        connection.execute(
            sa.insert(schema.app_setting),
            [
                {"user_id": USER, "key": "profile.height_mm", "value": "1800"},
                {"user_id": USER, "key": "profile.birth_date", "value": "1979-06-01"},
                {"user_id": USER, "key": "profile.sex", "value": "male"},
            ],
        )
        connection.execute(
            sa.insert(schema.body_measurement),
            [
                {
                    "user_id": USER, "metric_key": "body.weight", "value": 100_000 - 50 * week,
                    "measured_on": (first + timedelta(days=7 * week)).isoformat(), "created_at": STAMP,
                }
                for week in range(DAYS // 7)
            ],
        )  # fmt: skip
        connection.execute(
            sa.insert(schema.nutrition_plan).values(
                user_id=USER, start_date=first.isoformat(), created_at=STAMP, energy=2200
            )
        )
        for method, category, name in (("per_km", "cardio", "Course"), (None, "strength", "Squat")):
            connection.execute(
                sa.insert(schema.exercise).values(
                    user_id=USER,
                    name=name,
                    category=category,
                    location="gym",
                    energy_method=method,
                )
            )
        ids = list(
            connection.execute(sa.select(schema.exercise.c.id).order_by(schema.exercise.c.id)).scalars()
        )
        for n in range(SESSIONS):
            day = first + timedelta(days=int(n * DAYS / SESSIONS))
            session_id = connection.execute(
                sa.insert(schema.session).values(
                    user_id=USER,
                    local_date=day.isoformat(),
                    time_zone="Europe/Brussels",
                    started_at=f"{day.isoformat()}T17:00:00Z",
                    ended_at=f"{day.isoformat()}T18:00:00Z",
                    location="gym",
                    status="closed",
                    measured_kcal=600 if n % 10 == 0 else None,
                    source="device" if n % 10 == 0 else None,
                )
            ).inserted_primary_key[0]
            for position, exercise_id in enumerate(ids, start=1):
                row_id = connection.execute(
                    sa.insert(schema.session_exercise).values(
                        session_id=session_id, exercise_id=exercise_id, position=position
                    )
                ).inserted_primary_key[0]
                connection.execute(
                    sa.insert(schema.set_entry),
                    [
                        {
                            "session_exercise_id": row_id, "position": s, "type": "work", "reps": 8,
                            "duration_s": 600 if position == 1 else None,
                            "distance_m": 2000 if position == 1 else None,
                            "completed_at": f"{day.isoformat()}T17:{10 + s}:00Z",
                        }
                        for s in range(1, 4)
                    ],
                )  # fmt: skip
    return first


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_a_year_of_energy_and_the_day_view_medians_below_one_second(
    client: TestClient, migrated_engine: Engine
) -> None:
    first = _build(migrated_engine)

    def year() -> None:
        with migrated_engine.connect() as connection:
            found = energy.days_energy(connection, USER, first, LAST)
        assert len(found) == DAYS
        assert sum(1 for d in found.values() if d.sessions) >= SESSIONS * 0.9

    median = median_of(year, 10)
    print(f"days_energy over {DAYS} days median {median * 1000:.1f} ms")
    assert median < MEDIAN_LIMIT_S, f"days_energy: median {median * 1000:.1f} ms"

    days = [LAST - timedelta(days=offset) for offset in range(0, DAYS, 12)]
    state = {"index": 0}

    def day_view() -> None:
        day = days[state["index"] % len(days)]
        state["index"] += 1
        response = client.get(f"/nutrition/{day.isoformat()}", headers=PAGE)
        assert response.status_code == 200 and 'id="jour-energie"' in response.text

    median = median_of(day_view, 30)
    print(f"day view with energy median {median * 1000:.1f} ms")
    assert median < MEDIAN_LIMIT_S, f"day view: median {median * 1000:.1f} ms"
