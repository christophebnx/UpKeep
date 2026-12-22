"""N10 day log by week and month in real browsers (docs/ui-spec.md "N10 — Journal semaine et mois"):
clean render at 360 / 1280 px, light and dark, no horizontal scroll, the switch reaches each view in one
tap, week and month navigate, a day opens its day view, month cells are at least 48 px. Skipped when the
browser engine is not installed."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import LiveApp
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
    """A plan and three recent days of quick entries, one of them not marked complete."""
    now = datetime.now(UTC)
    today = _today()
    start = (today - timedelta(days=60)).isoformat()
    nutrition_plans.create(live_app.engine, 1, PlanForm(None, start, None, {"energy": "2200"}), now)
    for offset in range(1, 4):
        day = today - timedelta(days=offset)
        item = QuickInput("lunch", None, {"energy": str(1500 + offset * 100)})
        food_log.add_quick(live_app.engine, 1, day, item, now, today)
        if offset != 2:
            food_log.set_complete(live_app.engine, 1, day, True, now, today)
    return live_app


def _goto(watched: Watched, seeded: LiveApp, path: str) -> None:  # noqa: F811
    watched.page.goto(seeded.url + path)
    watched.page.wait_for_load_state("load")


def _switch(watched: Watched, key: str) -> None:  # noqa: F811
    watched.page.get_by_role("navigation", name=TEXT("food_log.view_nav")).get_by_role(
        "link", name=TEXT(f"food_log.view.{key}"), exact=True
    ).click()
    watched.page.wait_for_load_state("load")


def test_week_and_month_are_clean_with_big_targets(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page = watched.page
    for path in ("/nutrition/semaine", "/nutrition/mois"):
        _goto(watched, seeded, path)
        assert_clean(watched)
        assert page.evaluate(WIDER_THAN_VIEWPORT) == []
        heights = page.evaluate(
            "() => [...document.querySelectorAll('main a')]"
            ".map((a) => [a.getBoundingClientRect().width, a.getBoundingClientRect().height])"
        )
        assert heights and all(h >= 48 and w >= 48 for w, h in heights if w > 0), heights
    assert page.locator("main a.month-cell").count() >= 28
    assert page.locator("main a.month-cell[aria-current='date']").count() == 1


def test_switch_day_week_month_day_in_one_tap_each(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page = watched.page
    _goto(watched, seeded, f"/nutrition/{_today()}")
    _switch(watched, "week")
    assert "/nutrition/semaine/" in page.url
    _switch(watched, "month")
    assert "/nutrition/mois/" in page.url
    _switch(watched, "day")
    page.wait_for_url(f"**/nutrition/{_today()}")


def test_week_navigates_and_a_day_opens(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page = watched.page
    _goto(watched, seeded, "/nutrition/semaine")
    page.get_by_role("link", name=TEXT("macros.prev_week")).click()
    page.wait_for_url("**/nutrition/semaine/*")
    previous = page.url
    page.get_by_role("link", name=TEXT("macros.next_week")).click()
    page.wait_for_load_state("load")
    assert page.url != previous
    assert page.get_by_role("link", name=TEXT("macros.next_week")).count() == 1
    page.locator("main .period-days a").first.click()
    page.wait_for_url("**/nutrition/2*-*-*")
    assert page.locator("h1").inner_text() == TEXT("food_log.title")


def test_month_navigates_and_a_cell_opens_its_day(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page = watched.page
    _goto(watched, seeded, "/nutrition/mois")
    this_month = page.url
    page.get_by_role("link", name=TEXT("food_log.prev_month")).click()
    page.wait_for_url("**/nutrition/mois/*")
    assert page.url != this_month
    page.get_by_role("link", name=TEXT("food_log.next_month")).click()
    page.wait_for_load_state("load")
    page.get_by_role("link", name=TEXT("food_log.this_month")).count()
    yesterday = _today() - timedelta(days=1)
    _goto(watched, seeded, f"/nutrition/mois/{yesterday:%Y-%m}")
    page.locator(f"main a.month-cell[href='/nutrition/{yesterday}']").click()
    page.wait_for_url(f"**/nutrition/{yesterday}")
