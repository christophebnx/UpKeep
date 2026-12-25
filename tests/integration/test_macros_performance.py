"""The Macros pages and chart JSON on a year of daily entries (N7, N11): the full requests through the
TestClient, median of 10 rounds below 1 s."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.domain.indicators import monday
from upkeep.services import body, exercises, food_log, nutrition_plans, profile, sessions
from upkeep.services.body import MeasurementForm
from upkeep.services.exercises import ExerciseForm
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_plans import PlanForm

pytestmark = pytest.mark.timing

ROUNDS = 10
MEDIAN_LIMIT_S = 1.0
PAGE = {"accept": "text/html"}
TODAY = date(2026, 11, 3)
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
USER = 1


def median_of(request: Callable[[], None]) -> float:
    request()
    timings = []
    for _ in range(ROUNDS):
        started = time.perf_counter()
        request()
        timings.append(time.perf_counter() - started)
    return statistics.median(timings)


def fill(engine: Engine) -> None:
    first = TODAY - timedelta(days=364)
    # A profile and a weekly session: every day has an expenditure (N13, D-429).
    form = profile.ProfileForm("180", "1979-06-01", "male", "1,2")
    profile.save_profile(engine, USER, form, TODAY.isoformat())
    course = exercises.create(engine, USER, ExerciseForm("Course", "cardio", "gym", energy_method="per_km"))
    for week in range(52):
        started = NOW - timedelta(weeks=week)
        session_id = sessions.start(engine, USER, None, "gym", started, UTC)
        row = sessions.pick(engine, USER, session_id, None, course).block
        assert row is not None
        values = {"duration": "60:00", "distance": "8"}
        sessions.confirm_set(engine, USER, session_id, row.id, "work", values, started)
        sessions.close(engine, USER, session_id, started + timedelta(hours=1))
    for quarter in range(4):
        start = first + timedelta(days=91 * quarter)
        end = (start + timedelta(days=90)).isoformat() if quarter < 3 else None
        form = PlanForm(None, start.isoformat(), end, {"energy": "2200", "protein": "150"})
        nutrition_plans.create(engine, USER, form, NOW)
    for offset in range(365):
        day = first + timedelta(days=offset)
        item = QuickInput("lunch", None, {"energy": str(1800 + offset % 5 * 100), "protein": "120"})
        food_log.add_quick(engine, USER, day, item, NOW, TODAY)
        body.create(
            engine, USER, "body.weight", MeasurementForm("90", day.isoformat()), TODAY.isoformat(), NOW
        )


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_macros_medians_below_one_second(client: TestClient, migrated_engine: Engine) -> None:
    fill(migrated_engine)
    day = TODAY.isoformat()
    week = monday(TODAY).isoformat()
    paths = [
        f"/macros/{day}",
        f"/api/macros/jour/{day}",
        f"/macros/semaine/{week}",
        f"/api/macros/semaine/{week}/bilan",
        f"/api/macros/semaine/{week}/bilan?reference=maintenance",
        f"/macros/semaine/{week}?reference=maintenance",
        f"/api/macros/semaine/{week}/avancement",
        *(
            f"/api/macros/semaine/{week}?nutriment={key}"
            for key in ("energy", "protein", "carbohydrate", "fat")
        ),
    ]
    for path in paths:
        assert (
            median_of(lambda path=path: client.get(path, headers=PAGE).raise_for_status()) < MEDIAN_LIMIT_S
        ), path
