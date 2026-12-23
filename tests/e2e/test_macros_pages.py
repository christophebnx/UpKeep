"""N7 Macros pages in real browsers (docs/ui-spec.md "N7 — Macros"): clean render at 360 / 1280 px,
light and dark, no horizontal scroll, targets of 48 px, the charts drawn, two taps from the header,
and the plan-panel link. Skipped when the browser engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import LiveApp, _served, paired_cookies
from playwright._impl._api_structures import SetCookieParam
from playwright.sync_api import Browser, expect
from sqlalchemy.engine import Engine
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


def _prepare(engine: Engine) -> None:
    """A plan and a few days of quick entries, one of them not marked complete."""
    now = datetime.now(UTC)
    today = _today()
    start = (today - timedelta(days=30)).isoformat()
    nutrition_plans.create(engine, 1, PlanForm(None, start, None, {"energy": "2200", "protein": "150"}), now)
    for offset in range(1, 4):
        day = today - timedelta(days=offset)
        item = QuickInput(
            "lunch",
            None,
            {"energy": str(1500 + offset * 100), "protein": "100", "carbohydrate": "150", "fat": "50"},
        )
        food_log.add_quick(engine, 1, day, item, now, today)
        if offset != 2:
            food_log.set_complete(engine, 1, day, True, now, today)


@pytest.fixture(scope="module")
def seeded(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    """Its own app: entries of other modules on the shared one would change the balance."""
    del browser  # a new app for each engine
    yield from _served(tmp_path_factory.mktemp("macros"), _prepare)


@pytest.fixture(scope="module")
def live_server(seeded: LiveApp) -> str:
    return seeded.url


@pytest.fixture(scope="module")
def device_cookies(seeded: LiveApp) -> list[SetCookieParam]:
    return paired_cookies(seeded, "macros")


def _week_path() -> str:
    """The week of yesterday: it holds a counted day even when today is a Monday."""
    yesterday = _today() - timedelta(days=1)
    return f"/macros/semaine/{(yesterday - timedelta(days=yesterday.weekday())).isoformat()}"


def _paths() -> list[str]:
    day = (_today() - timedelta(days=1)).isoformat()
    return [f"/macros/{day}", _week_path()]


def test_pages_are_clean_and_charts_are_drawn(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page = watched.page
    for path in _paths():
        page.goto(seeded.url + path)
        page.wait_for_load_state("load")
        canvases = page.locator("canvas[data-chart-src]")
        count = canvases.count()
        assert count == (6 if "semaine" in path else 1)  # balance, progress, four macros
        expect(page.locator("canvas[data-chart-state='ready']")).to_have_count(count)
        assert_clean(watched)
        assert page.evaluate(WIDER_THAN_VIEWPORT) == []
        heights = page.evaluate(
            "() => [...document.querySelectorAll('main a.button')]"
            ".map((a) => a.getBoundingClientRect().height)"
        )
        assert all(height >= 48 for height in heights), heights


BALANCE_CHART = """() => {
  const chart = Chart.getChart(document.querySelector("#bilan-semaine canvas"));
  const axis = chart.scales.y;
  const metas = chart.getSortedVisibleDatasetMetas();
  const bars = chart.data.datasets[0];
  const zeroColour = chart.config.options.scales.y.grid.color;  // unresolved
  return {
    types: metas.map((meta) => meta.type),
    values: bars.data,
    below: metas[0].data.filter((bar, i) => bars.data[i] < 0 && bar.y > axis.getPixelForValue(0)).length,
    min: axis.min,
    spanGaps: chart.data.datasets[1].spanGaps,
    zeroStronger: typeof zeroColour === "function"
      && zeroColour({tick: {value: 0}}) !== zeroColour({tick: {value: 100}}),
  };
}"""


def test_the_week_balance_draws_bars_below_zero_under_the_line_and_opens_its_table(
    watched: Watched,  # noqa: F811
    seeded: LiveApp,
) -> None:
    page = watched.page
    page.goto(seeded.url + _week_path())
    section = page.locator("#bilan-semaine")
    expect(section.locator("canvas[data-chart-state='ready']")).to_have_count(1)
    expect(section.locator("canvas")).to_be_visible()
    found = page.evaluate(BALANCE_CHART)
    negatives = [value for value in found["values"] if value is not None and value < 0]
    assert negatives and found["below"] == len(negatives)
    assert found["min"] < 0 and found["spanGaps"] is False and found["zeroStronger"]
    assert found["types"][-1] == "bar" and found["types"][0] == "line"  # drawn last to first
    summary = section.locator(".chart-data__summary")
    assert summary.bounding_box()["height"] >= 48
    summary.click()
    expect(section.locator("tbody tr")).to_have_count(7)
    links = section.locator("tbody a.inline-link").evaluate_all(
        "(all) => all.map((a) => a.getBoundingClientRect().height)"
    )
    assert all(height >= 48 for height in links), links
    assert page.locator("main [style]:not(canvas):not(.chart), main script").count() == 0
    assert_clean(watched)
    assert page.evaluate(WIDER_THAN_VIEWPORT) == []


BALANCE_AXIS = """() => {
  const chart = Chart.getChart(document.querySelector("#bilan-semaine canvas"));
  const axis = chart.scales.y;
  return {min: axis.min, max: axis.max, ticks: axis.ticks.map((tick) => tick.label)};
}"""


def test_the_balance_axis_writes_the_minus_sign_and_centres_a_week_on_target(
    watched: Watched,  # noqa: F811
    seeded: LiveApp,
) -> None:
    """Negative ticks carry U+2212 like the tooltips and the table (D-390); a week whose counted
    days are exactly on target keeps 0 in the middle of the axis, not at its bottom (D-391)."""
    page = watched.page
    page.goto(seeded.url + _week_path())
    expect(page.locator("#bilan-semaine canvas[data-chart-state='ready']")).to_have_count(1)
    ticks = page.evaluate(BALANCE_AXIS)["ticks"]
    assert any(label.startswith("\u2212") for label in ticks), ticks
    assert not any("-" in label for label in ticks), ticks
    today = _today()
    day = today - timedelta(days=21)
    now = datetime.now(UTC)
    if not food_log.day(seeded.engine, 1, day, today).complete:  # once per module
        item = QuickInput("lunch", None, {"energy": "2200"})
        food_log.add_quick(seeded.engine, 1, day, item, now, today)
        food_log.set_complete(seeded.engine, 1, day, True, now, today)
    page.goto(f"{seeded.url}/macros/semaine/{(day - timedelta(days=day.weekday())).isoformat()}")
    expect(page.locator("#bilan-semaine canvas[data-chart-state='ready']")).to_have_count(1)
    found = page.evaluate(BALANCE_AXIS)
    assert found["min"] < 0 < found["max"], found
    assert_clean(watched)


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
