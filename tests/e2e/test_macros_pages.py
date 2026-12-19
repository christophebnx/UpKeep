"""N7 Macros pages in real browsers (docs/ui-spec.md "N7 — Macros"): clean render at 360 / 1280 px,
light and dark, no horizontal scroll, targets of 48 px, the charts drawn, two taps from the header,
and the plan-panel link. Skipped when the browser engine is not installed."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import LiveApp
from playwright.sync_api import expect
from test_pages import Watched
from test_variables import WIDER_THAN_VIEWPORT, assert_clean, watched  # noqa: F401

from upkeep.services import food_log, nutrition_plans
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_plans import PlanForm
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text


def _today() -> date:
    return datetime.now(ZoneInfo("Europe/Brussels")).date()


@pytest.fixture(scope="module")
def seeded(live_app: LiveApp) -> LiveApp:
    """A plan and a few days of quick entries, one of them not marked complete."""
    now = datetime.now(UTC)
    today = _today()
    start = (today - timedelta(days=30)).isoformat()
    nutrition_plans.create(
        live_app.engine, 1, PlanForm(None, start, None, {"energy": "2200", "protein": "150"}), now
    )
    for offset in range(1, 4):
        day = today - timedelta(days=offset)
        item = QuickInput(
            "lunch",
            None,
            {"energy": str(1500 + offset * 100), "protein": "100", "carbohydrate": "150", "fat": "50"},
        )
        food_log.add_quick(live_app.engine, 1, day, item, now, today)
        if offset != 2:
            food_log.set_complete(live_app.engine, 1, day, True, now, today)
    return live_app


def _paths() -> list[str]:
    day = (_today() - timedelta(days=1)).isoformat()
    return [f"/macros/{day}", "/macros/semaine"]


def test_pages_are_clean_and_charts_are_drawn(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page = watched.page
    for path in _paths():
        page.goto(seeded.url + path)
        page.wait_for_load_state("load")
        canvases = page.locator("canvas[data-chart-src]")
        count = canvases.count()
        assert count == (4 if "semaine" in path else 1)
        expect(page.locator("canvas[data-chart-state='ready']")).to_have_count(count)
        assert_clean(watched)
        assert page.evaluate(WIDER_THAN_VIEWPORT) == []
        heights = page.evaluate(
            "() => [...document.querySelectorAll('main a.button')]"
            ".map((a) => a.getBoundingClientRect().height)"
        )
        assert all(height >= 48 for height in heights), heights


def test_the_menu_reaches_macros_in_two_taps_and_the_panel_link_works(
    watched: Watched,  # noqa: F811
    seeded: LiveApp,
) -> None:
    page = watched.page
    page.goto(seeded.url + "/corps")
    page.locator(".site-nav__summary", has_text=TEXT("nav.menu.progress")).click()
    page.locator('.site-nav__link[href="/macros"]').click()
    page.wait_for_url("**/macros")
    day = (_today() - timedelta(days=1)).isoformat()
    page.goto(seeded.url + f"/nutrition/{day}")
    page.get_by_role("link", name=TEXT("plan.macros_link")).click()
    page.wait_for_url(f"**/macros/{day}")
