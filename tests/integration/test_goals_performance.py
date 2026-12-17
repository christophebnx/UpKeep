"""Goals timing on one simulated year (G1 test plan, brief section 8): a year of sessions with runs
and RM tests, of food log (200 complete days), daily weights, weekly body fat and girths, a profile
and an open-ended plan, with goals on weight, body fat, waist, pace, distance and the 1RM of two
lifts. `/objectifs`, `/objectifs/{id}` and `/` each under 1 s (median), and `goals_overview`
issues fewer than 30 statements whatever the history. Like the other performance tests it runs in
the default parallel invocation, so only the median is asserted. To time it alone:
`uv run pytest -q tests/integration/test_goals_performance.py`."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from datetime import date, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from support import food_log as food_log_history
from support import history

from upkeep.services import goal_progress
from upkeep.storage import schema

pytestmark = pytest.mark.timing

USER = 1
STAMP = "2026-11-03T18:04:05Z"
TODAY = date(2026, 11, 3)
DAYS = 365
MEDIAN_LIMIT_S = 1.0
ROUNDS = 30
STATEMENT_LIMIT = 30
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}


def median_of(call: Callable[[], None], rounds: int) -> float:
    call()  # untimed: templates compiled, caches warm
    timings = []
    for _ in range(rounds):
        started = time.perf_counter()
        call()
        timings.append(time.perf_counter() - started)
    return statistics.median(timings)


def _day(back: int) -> str:
    return (TODAY - timedelta(days=back)).isoformat()


def _body_year(engine: Engine) -> None:
    first = TODAY - timedelta(days=DAYS - 1)
    rows = []
    for offset in range(DAYS):
        day = (first + timedelta(days=offset)).isoformat()
        rows.append(
            {"user_id": USER, "metric_key": "body.weight", "value": 105_000 - 15 * offset + offset % 7 * 100,
             "measured_on": day, "created_at": STAMP}
        )  # fmt: skip
        if offset % 7 == 0:
            rows.append(
                {"user_id": USER, "metric_key": "body.body_fat", "value": 320 - offset // 7,
                 "measured_on": day, "created_at": STAMP}
            )  # fmt: skip
            rows.append(
                {"user_id": USER, "metric_key": "body.waist", "value": 1000 - offset // 7,
                 "measured_on": day, "created_at": STAMP}
            )  # fmt: skip
    with engine.begin() as connection:
        connection.execute(sa.insert(schema.body_measurement), rows)
        connection.execute(
            sa.insert(schema.app_setting),
            [
                {"user_id": USER, "key": "profile.height_mm", "value": "1800"},
                {"user_id": USER, "key": "profile.birth_date", "value": "1979-06-01"},
                {"user_id": USER, "key": "profile.sex", "value": "male"},
            ],
        )
        connection.execute(
            sa.insert(schema.nutrition_plan).values(
                user_id=USER, start_date=first.isoformat(), created_at=STAMP, energy=2200, sugars=50_000
            )
        )
        # the log builder completes its first 200 days; make ten of the last fourteen complete too
        connection.execute(
            sa.insert(schema.food_day),
            [
                {"user_id": USER, "local_date": _day(back), "completed_at": STAMP}
                for back in range(1, 11)
            ],
        )  # fmt: skip


def _goals(client: TestClient, built: history.YearHistory) -> None:
    run, squat, bench = built.cardio_id, built.exercise_ids[0], built.exercise_ids[1]
    goals: list[dict[str, str]] = [
        {"metric_key": "body.weight", "comparator": "at_most", "target": "80", "deadline": "2027-09-01"},
        {"metric_key": "body.body_fat", "comparator": "at_most", "target": "20"},
        {"metric_key": "body.waist", "comparator": "at_most", "target": "85"},
        {
            "metric_key": "performance.best_pace",
            "target": "6:00",
            "exercise_id": str(run),
            "min_distance": "5",
        },
        {
            "metric_key": "performance.best_distance",
            "comparator": "at_least",
            "target": "10",
            "exercise_id": str(run),
        },
        {"metric_key": "performance.e1rm", "target": "150", "exercise_id": str(squat)},
        {"metric_key": "performance.e1rm", "target": "120", "exercise_id": str(bench)},
    ]  # fmt: skip
    for body in goals:
        assert client.post("/objectifs", json=body, headers=HTMX).status_code == 204, body


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_goals_pages_and_home_median_below_one_second(client: TestClient, migrated_engine: Engine) -> None:
    built = history.build(migrated_engine, tracking=True)
    food_log_history.build(migrated_engine)
    _body_year(migrated_engine)
    _goals(client, built)

    def fetch(path: str, marker: str) -> Callable[[], None]:
        def call() -> None:
            response = client.get(path, headers=PAGE)
            assert response.status_code == 200 and marker in response.text

        return call

    results = {}
    for label, path, marker in (
        ("/objectifs", "/objectifs", "goal__progress"),
        ("/objectifs/{weight}", "/objectifs/1", "objectif-progression-titre"),
        ("/objectifs/{1RM}", "/objectifs/6", "objectif-progression-titre"),
        ("/", "/", "Mes objectifs"),
    ):
        results[label] = median_of(fetch(path, marker), ROUNDS)
        print(f"{label} median {results[label] * 1000:.1f} ms")
    slow = {label: value for label, value in results.items() if value >= MEDIAN_LIMIT_S}
    assert not slow, f"medians over {MEDIAN_LIMIT_S} s: {slow}"


def test_goals_overview_statement_count_is_bounded(client: TestClient, migrated_engine: Engine) -> None:
    built = history.build(migrated_engine, tracking=True)
    food_log_history.build(migrated_engine)
    _body_year(migrated_engine)
    _goals(client, built)
    statements: list[str] = []

    @event.listens_for(migrated_engine, "before_cursor_execute")
    def _count(
        connection: object, cursor: object, statement: str, parameters: object, context: object, many: bool
    ) -> None:
        statements.append(statement)

    goal_progress.goals_overview(migrated_engine, USER, TODAY)
    event.remove(migrated_engine, "before_cursor_execute", _count)
    assert len(statements) < STATEMENT_LIMIT, len(statements)
