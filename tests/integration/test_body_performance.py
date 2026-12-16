"""The Corps page and its chart JSON on three years of daily weights and weekly body fat (D-071):
the full requests through the TestClient, median of 10 rounds below 1 s."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.domain import body
from upkeep.domain.metrics import get as metric
from upkeep.domain.timestamps import to_text
from upkeep.storage import body as queries

pytestmark = pytest.mark.timing

ROUNDS = 10
MEDIAN_LIMIT_S = 1.0
PAGE = {"accept": "text/html"}
TODAY = date(2026, 11, 3)


def median_of(request: Callable[[], None]) -> float:
    request()
    timings = []
    for _ in range(ROUNDS):
        started = time.perf_counter()
        request()
        timings.append(time.perf_counter() - started)
    return statistics.median(timings)


def fill(engine: Engine) -> None:
    created = to_text(datetime(2026, 11, 3, tzinfo=UTC))
    today = TODAY.isoformat()
    with engine.begin() as connection:
        for offset in range(3 * 365):
            day = (TODAY - timedelta(days=offset)).isoformat()
            weight = body.measurement_draft(
                metric("body.weight"), f"{90 + offset % 7},{offset % 10}", day, "", "", "", today=today
            )
            queries.insert(connection, 1, weight, created)
            if offset % 7 == 0:
                fat = body.measurement_draft(
                    metric("body.body_fat"), f"{20 + offset % 5}", day, "", "", "", today=today
                )
                queries.insert(connection, 1, fat, created)


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_body_page_and_chart_medians_below_one_second(client: TestClient, migrated_engine: Engine) -> None:
    fill(migrated_engine)
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM body_measurement")).scalar_one() > 1_000

    def page() -> None:
        assert client.get("/corps", headers=PAGE).status_code == 200

    def chart() -> None:
        assert client.get("/api/corps/graphique?metrique=body.weight").status_code == 200

    assert median_of(page) < MEDIAN_LIMIT_S
    assert median_of(chart) < MEDIAN_LIMIT_S
