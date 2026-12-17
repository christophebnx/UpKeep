"""The draft page at CIQUAL size (A1): 3 500 generated foods and a 10-item parse, median of 30
`GET /repas-texte/{id}` under 1 s. To time it alone:
`uv run pytest -q tests/integration/test_meal_text_performance.py`."""

from __future__ import annotations

import json
import statistics
import time
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm, StaticGateway
from test_food_search_performance import _insert

from upkeep.config import Settings
from upkeep.services import devices
from upkeep.web.app import create_app
from upkeep.web.auth import COOKIE_NAME

pytestmark = pytest.mark.timing

NOW = datetime(2026, 11, 3, 12, 0, 0, tzinfo=UTC)
CALLS = 30
MEDIAN_LIMIT_S = 1.0
NAMES = ("lentilles", "poulet", "pomme de terre", "yaourt nature", "carotte", "saumon", "riz basmati",
         "fromage blanc", "haricots rouges", "courgette")  # fmt: skip
EXTRACTION = {
    "items": [{"name": name, "quantity": 100 + 10 * i, "unit": "g"} for i, name in enumerate(NAMES)]
}


@pytest.fixture
def ai_client(settings: Settings, migrated_engine: Engine) -> Iterator[TestClient]:
    app = create_app(
        settings,
        migrated_engine,
        clock=lambda: NOW,
        run_scheduler=False,
        ai=StaticGateway(FakeLlm(json.dumps(EXTRACTION))),
    )
    with TestClient(app) as client:
        token = devices.pair(
            migrated_engine, devices.add_device(migrated_engine, "perf", NOW).code, NOW
        ).token
        assert token is not None
        client.cookies.set(COOKIE_NAME, token)
        yield client


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_the_draft_page_median_below_one_second(ai_client: TestClient, migrated_engine: Engine) -> None:
    _insert(migrated_engine)
    body = {"text": ", ".join(NAMES), "local_date": "2026-11-03", "meal": "lunch"}
    created = ai_client.post("/repas-texte", json=body, headers={"hx-request": "true"})
    url = created.headers["HX-Redirect"]
    first = ai_client.get(url, headers={"accept": "text/html"})
    assert first.status_code == 200 and first.text.count('<fieldset class="draft-row') >= len(NAMES)
    timings: list[float] = []
    for _ in range(CALLS):
        started = time.perf_counter()
        page = ai_client.get(url, headers={"accept": "text/html"})
        timings.append(time.perf_counter() - started)
        assert page.status_code == 200
    median = statistics.median(timings)
    print(f"draft page median {median * 1000:.1f} ms, worst {max(timings) * 1000:.1f} ms")
    assert median < MEDIAN_LIMIT_S
