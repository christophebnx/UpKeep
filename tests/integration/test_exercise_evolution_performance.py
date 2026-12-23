"""Evolution timing on three years of simulated history (P1, D-386): the page with the evolution
and its chart JSON, median of 10 below 1 s through the TestClient."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.history import build
from test_progress_performance import MEDIAN_LIMIT_S, PAGE, median_of

pytestmark = pytest.mark.timing


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_evolution_medians_below_one_second(client: TestClient, migrated_engine: Engine) -> None:
    history = build(migrated_engine, tracking=True, weeks=156)
    assert history.sets >= 15000
    squat, press = history.exercise_ids[0], history.exercise_ids[3]
    resistance, seat = f"var_{history.resistance}", f"var_{history.seat}"
    paths = (
        f"/progression/{squat}?serie={resistance}",
        f"/api/progression/{squat}/seances?serie=sets",
        f"/api/progression/{squat}/seances?serie={resistance}",
        f"/api/progression/{press}/seances?serie={seat}",
        f"/api/progression/{history.cardio_id}/seances?serie=total_distance",
    )
    for path in paths:
        median = median_of(lambda path=path: client.get(path, headers=PAGE).raise_for_status())
        assert median < MEDIAN_LIMIT_S, f"{path}: median {median * 1000:.1f} ms"
