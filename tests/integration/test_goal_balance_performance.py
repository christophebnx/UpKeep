"""Goal balance timing on one simulated year (N8 test plan): a year of sessions, of food log, daily
weights and weekly body fat, a profile and an open-ended plan, a weight goal started 365 days ago.
`/objectifs/{id}` and `GET /api/objectifs/{id}/bilan` each under 1 s (median), and `goal_balance`
issues fewer than 20 statements whatever the range, none of them a write. Like the other performance
tests it only asserts the median and is skipped in a parallel worker (D-197). To time it alone:
`uv run pytest -q tests/integration/test_goal_balance_performance.py`."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from datetime import UTC, date, timedelta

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
STATEMENT_LIMIT = 20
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


def _weight_goal(client: TestClient, engine: Engine) -> None:
    body = {"metric_key": "body.weight", "comparator": "at_most", "target": "80"}
    assert client.post("/objectifs", json=body, headers=HTMX).status_code == 204
    started = f"{_day(DAYS - 1)}T10:00:00Z"
    with engine.begin() as connection:
        connection.execute(sa.update(schema.goal).values(created_at=started))


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_goal_balance_page_and_chart_median_below_one_second(
    client: TestClient, migrated_engine: Engine
) -> None:
    history.build(migrated_engine, tracking=True)
    food_log_history.build(migrated_engine)
    _body_year(migrated_engine)
    _weight_goal(client, migrated_engine)
    page = client.get("/objectifs/1", headers=PAGE)
    assert page.status_code == 200 and "data-chart-src" in page.text
    assert len(client.get("/api/objectifs/1/bilan").json()["labels"]) >= DAYS - 1

    def fetch(path: str, marker: str) -> Callable[[], None]:
        def call() -> None:
            response = client.get(path, headers=PAGE)
            assert response.status_code == 200 and marker in response.text

        return call

    results = {}
    for label, path, marker in (
        ("/objectifs/{id}", "/objectifs/1", "objectif-bilan"),
        ("/api/objectifs/{id}/bilan", "/api/objectifs/1/bilan", "labels"),
    ):
        results[label] = median_of(fetch(path, marker), ROUNDS)
        print(f"{label} median {results[label] * 1000:.1f} ms")
    slow = {label: value for label, value in results.items() if value >= MEDIAN_LIMIT_S}
    assert not slow, f"medians over {MEDIAN_LIMIT_S} s: {slow}"


def test_goal_balance_statement_count_is_bounded_and_read_only(
    client: TestClient, migrated_engine: Engine
) -> None:
    history.build(migrated_engine, tracking=True)
    food_log_history.build(migrated_engine)
    _body_year(migrated_engine)
    _weight_goal(client, migrated_engine)
    statements: list[str] = []

    @event.listens_for(migrated_engine, "before_cursor_execute")
    def _count(
        connection: object, cursor: object, statement: str, parameters: object, context: object, many: bool
    ) -> None:
        statements.append(statement)

    found = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC)
    event.remove(migrated_engine, "before_cursor_execute", _count)
    assert found is not None and found.balance.counted > 100
    assert len(statements) < STATEMENT_LIMIT, len(statements)
    assert not [
        text for text in statements if text.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
    ]
