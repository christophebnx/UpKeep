"""N12 « Avancement de la semaine » in real browsers (docs/ui-spec.md "N12"): clean render at 360 /
1280 px, light and dark, the chart drawn with a bar past its 100 % mark and the « Prévu à ce jour »
points, the table toggle and no horizontal scroll. Its own app: the plan and entries of the shared
one would change the figures. Skipped when the browser engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import LiveApp, _served, paired_cookies
from playwright._impl._api_structures import SetCookieParam
from playwright.sync_api import Browser, expect
from sqlalchemy.engine import Engine
from test_pages import SCHEMES, WIDTHS, Watched
from test_variables import WIDER_THAN_VIEWPORT, assert_clean

from upkeep.services import food_log, nutrition_plans
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_plans import PlanForm

pytestmark = pytest.mark.browser


def _today() -> date:
    return datetime.now(ZoneInfo("Europe/Brussels")).date()


def _prepare(engine: Engine) -> None:
    """Energy and protein targets; today marked complete, its protein far past the week's (210 g)."""
    now = datetime.now(UTC)
    today = _today()
    start = (today - timedelta(days=30)).isoformat()
    nutrition_plans.create(engine, 1, PlanForm(None, start, None, {"energy": "2000", "protein": "30"}), now)
    for _ in range(3):
        item = QuickInput("lunch", None, {"energy": "1000", "protein": "100", "fat": "40"})
        food_log.add_quick(engine, 1, today, item, now, today)
    food_log.set_complete(engine, 1, today, True, now, today)


@pytest.fixture(scope="module")
def progress_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser  # a new app for each engine
    yield from _served(tmp_path_factory.mktemp("progress"), _prepare)


@pytest.fixture(scope="module")
def progress_cookies(progress_app: LiveApp) -> list[SetCookieParam]:
    return paired_cookies(progress_app, "n12")


@pytest.fixture(params=[(w, s) for w in WIDTHS for s in SCHEMES], ids=lambda p: f"{p[0]}px-{p[1]}")
def view(
    request: pytest.FixtureRequest,
    browser: Browser,
    progress_app: LiveApp,
    progress_cookies: list[SetCookieParam],
) -> Iterator[Watched]:
    width, scheme = request.param
    context = browser.new_context(viewport={"width": width, "height": 800}, color_scheme=scheme)
    context.add_cookies(progress_cookies)
    yield Watched(context.new_page(), progress_app.url, scheme)
    context.close()


# pixels along the value axis: the protein bar's end, its 100 % mark and its « Prévu à ce jour » point
CHART = """() => {
  const chart = Chart.getChart(document.querySelector("#avancement-semaine canvas"));
  const [bars, marks, points] = chart.data.datasets.map((_, i) => chart.getDatasetMeta(i).data);
  return {
    horizontal: chart.options.indexAxis,
    bar: bars[1].x, mark: marks[1].x, right: chart.chartArea.right,
    point: points[1].x, expected: chart.scales.x.getPixelForValue(chart.data.datasets[2].data[1]),
    value: chart.data.datasets[0].data[1],
    ring: chart.data.datasets[2].borderColor,
    surface: getComputedStyle(document.documentElement).getPropertyValue("--color-surface").trim(),
  };
}"""


def test_the_progress_section_is_drawn_past_100_and_opens_its_table(
    view: Watched, progress_app: LiveApp
) -> None:
    page = view.page
    today = _today()
    page.goto(progress_app.url + f"/macros/semaine/{(today - timedelta(days=today.weekday())).isoformat()}")
    section = page.locator("#avancement-semaine")
    canvas = section.locator("canvas")
    expect(section.locator("canvas[data-chart-state='ready']")).to_have_count(1)
    expect(canvas).to_be_visible()
    box = canvas.bounding_box()
    assert box is not None and box["height"] > 100 and box["width"] > 200
    found = page.evaluate(CHART)
    assert found["horizontal"] == "y" and found["value"] > 100
    assert found["mark"] < found["bar"] <= found["right"] + 0.5  # past the mark, not clipped
    assert abs(found["point"] - found["expected"]) < 1
    assert found["ring"] == found["surface"]
    expect(section.locator(".chart-legend__item")).to_have_count(3)
    expect(section.locator(".plan-row")).to_have_count(4)
    expect(section.locator("table")).to_be_hidden()
    summary = section.locator(".chart-data__summary")
    assert summary.bounding_box()["height"] >= 48
    summary.click()
    expect(section.locator("table")).to_be_visible()
    expect(section.locator("thead th")).to_have_count(5)
    expect(section.locator("tbody tr")).to_have_count(4)
    wrapping = section.locator("tbody td:nth-child(n + 4)").evaluate_all(
        "(cells) => cells.map((cell) => getComputedStyle(cell).whiteSpace)"
    )
    assert wrapping == ["nowrap"] * 8
    assert section.locator(".data-table__scroll").evaluate("(el) => el.scrollWidth <= el.clientWidth")
    assert page.locator("main [style]:not(canvas):not(.chart), main script").count() == 0
    assert_clean(view)
    assert page.evaluate(WIDER_THAN_VIEWPORT) == []
