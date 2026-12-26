"""N13 « Macros » against maintenance in real browsers at 360 px (docs/ui-spec.md, design note
2026-12-25): the day chart with its triangle, the reference chips of the week balance, the week
progress and energy markers, a day without expenditure named, no horizontal scroll. Its own app:
the profile, weights and plan of the shared one would change the figures. Weights start two days
into the week two weeks back, so that week has days without expenditure and the last one none.
Skipped when the browser engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import LiveApp, _served, paired_cookies
from playwright._impl._api_structures import SetCookieParam
from playwright.sync_api import Browser, Locator, expect
from sqlalchemy.engine import Engine
from test_pages import SCHEMES, Watched
from test_variables import WIDER_THAN_VIEWPORT, assert_clean

from upkeep.services import body, food_log, nutrition_plans, profile
from upkeep.services.body import MeasurementForm
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_plans import PlanForm

pytestmark = pytest.mark.browser


def _today() -> date:
    return datetime.now(ZoneInfo("Europe/Brussels")).date()


def _monday(weeks_back: int) -> date:
    today = _today()
    return today - timedelta(days=today.weekday() + 7 * weeks_back)


def _prepare(engine: Engine) -> None:
    """Target 2 000 kcal, below the maintenance of a 100 kg man; entries on the Monday and
    Wednesday two weeks back (the weight starts that Wednesday) and on two days of last week."""
    now = datetime.now(UTC)
    today = _today()
    form = profile.ProfileForm("180", "1979-06-01", "male", "1,2")
    profile.save_profile(engine, 1, form, today.isoformat())
    weighed = MeasurementForm("100", (_monday(2) + timedelta(days=2)).isoformat())
    body.create(engine, 1, "body.weight", weighed, today.isoformat(), now)
    start = (today - timedelta(days=60)).isoformat()
    nutrition_plans.create(engine, 1, PlanForm(None, start, None, {"energy": "2000"}), now)
    for weeks, offset in ((2, 0), (2, 2), (1, 0), (1, 1)):
        day = _monday(weeks) + timedelta(days=offset)
        food_log.add_quick(engine, 1, day, QuickInput("lunch", None, {"energy": "1800"}), now, today)
        food_log.set_complete(engine, 1, day, True, now, today)


@pytest.fixture(scope="module")
def maintenance_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser  # a new app for each engine
    yield from _served(tmp_path_factory.mktemp("maintenance"), _prepare)


@pytest.fixture(scope="module")
def maintenance_cookies(maintenance_app: LiveApp) -> list[SetCookieParam]:
    return paired_cookies(maintenance_app, "n13")


@pytest.fixture(params=SCHEMES)
def phone(
    request: pytest.FixtureRequest,
    browser: Browser,
    maintenance_app: LiveApp,
    maintenance_cookies: list[SetCookieParam],
) -> Iterator[Watched]:
    context = browser.new_context(viewport={"width": 360, "height": 800}, color_scheme=request.param)
    context.add_cookies(maintenance_cookies)
    yield Watched(context.new_page(), maintenance_app.url, request.param)
    context.close()


def _no_overflow(view: Watched) -> None:
    assert_clean(view)
    assert view.page.evaluate(WIDER_THAN_VIEWPORT) == []


def _drawn(section: Locator) -> None:
    expect(section.locator("canvas[data-chart-state='ready']")).to_have_count(1)
    expect(section.locator("canvas")).to_be_visible()


# the dataset in slot 3: its marker shape and the values it draws
MARKER = """(selector) => {
  const set = Chart.getChart(document.querySelector(selector)).data.datasets[3];
  return {shape: set.pointStyle, values: set.data.filter((value) => value !== null)};
}"""


def test_the_day_page_marks_target_and_maintenance(phone: Watched, maintenance_app: LiveApp) -> None:
    page = phone.page
    page.goto(f"{maintenance_app.url}/macros/{_monday(1)}")
    expect(page.locator("canvas[data-chart-state='ready']")).to_have_count(1)
    legend = page.locator(".chart-legend__item")
    expect(legend).to_have_count(3)
    expect(legend).to_contain_text(["Mangé", "Cible", "Maintenance"])
    found = page.evaluate(MARKER, "canvas[data-chart-src]")
    assert found["shape"] == "triangle" and len(found["values"]) == 1 and found["values"][0] > 100
    expect(page.locator("main")).to_contain_text("déficit de")
    page.locator(".chart-data__summary").click()
    row = page.locator("tbody tr", has=page.locator("th", has_text="Maintenance"))
    expect(row).to_be_visible()
    expect(row.locator("td")).to_contain_text("déficit de")
    _no_overflow(phone)


def test_the_balance_chips_switch_the_chart(phone: Watched, maintenance_app: LiveApp) -> None:
    page = phone.page
    path = f"/macros/semaine/{_monday(1)}"
    page.goto(maintenance_app.url + path)
    section = page.locator("#bilan-semaine")
    chips = section.locator(".chart-switch a")
    expect(chips).to_have_text(["Cible", "Maintenance"])
    expect(chips.nth(0)).to_have_attribute("aria-current", "true")
    for chip in chips.all():
        box = chip.bounding_box()
        assert box is not None and box["height"] >= 48 and box["width"] >= 48, box
    _drawn(section)
    canvas = section.locator("canvas")
    assert not (canvas.get_attribute("data-chart-src") or "").endswith("maintenance")
    for label, key in (("Maintenance", "maintenance"), ("Cible", "cible")):
        section.locator(".chart-switch a", has_text=label).click()
        page.wait_for_url(f"**{path}?reference={key}#bilan-semaine")
        current = section.locator(".chart-switch a[aria-current='true']")
        expect(current).to_have_text(label)
        _drawn(section)
        source = canvas.get_attribute("data-chart-src") or ""
        assert source.endswith("?reference=maintenance") is (key == "maintenance")
        expect(section.locator(".macro-balance")).to_have_count(2)
        _no_overflow(phone)


def test_progress_and_energy_charts_draw_the_maintenance(phone: Watched, maintenance_app: LiveApp) -> None:
    page = phone.page
    page.goto(f"{maintenance_app.url}/macros/semaine/{_monday(1)}")
    progress = page.locator("#avancement-semaine")
    _drawn(progress)
    expect(progress.locator(".chart-legend__item")).to_contain_text(["Mangé", "Cible", "Maintenance"])
    assert page.evaluate(MARKER, "#avancement-semaine canvas")["shape"] == "triangle"
    energy = page.locator("canvas[data-chart-src$='nutriment=energy']")
    expect(energy).to_have_attribute("data-chart-state", "ready")
    assert len(page.evaluate(MARKER, "canvas[data-chart-src$='nutriment=energy']")["values"]) == 7
    for summary in page.locator(".chart-data__summary").all():
        summary.click()
    expect(page.locator("#donnees-maintenance")).to_be_attached()
    _no_overflow(phone)


def test_days_without_expenditure_are_named(phone: Watched, maintenance_app: LiveApp) -> None:
    page = phone.page
    monday = _monday(2)
    page.goto(f"{maintenance_app.url}/macros/semaine/{monday}")
    section = page.locator("#bilan-semaine")
    named = section.locator("p", has_text="Sans maintenance (poids ou profil manquant)")
    expect(named).to_contain_text("lun.")
    expect(named).not_to_contain_text("mer.")
    expect(page.locator("#avancement-semaine")).to_contain_text("Sans maintenance")
    _no_overflow(phone)
    page.goto(f"{maintenance_app.url}/macros/{monday}")
    expect(page.locator("main")).to_contain_text("Sans maintenance (poids ou profil manquant)")
    expect(page.locator(".chart-legend__item")).to_have_count(2)
    _no_overflow(phone)
