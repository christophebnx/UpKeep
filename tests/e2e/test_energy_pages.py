"""E1 energy in real browsers (docs/ui-spec.md "E1 — "): the day view with the energy panel and its
details open, the session energy section and its form, the exercise form with the energy fields, at
360 and 1280 px, light and dark (no overflow, no CSP error, no inline script or style, 48 px
targets), and the override saved in place. Skipped when the browser engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from conftest import LiveApp, _served
from playwright.sync_api import Browser, Page, expect
from sqlalchemy.engine import Engine
from test_food_log_pages import paired
from test_food_pages import check_page
from test_pages import SCHEMES, WIDTHS, Watched

from upkeep.services import body, exercises, nutrition_plans, sessions
from upkeep.services.body import MeasurementForm
from upkeep.services.exercises import ExerciseForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
USER = 1
DAY = "2020-06-15"
START = datetime(2020, 6, 15, 15, 0, 0, tzinfo=UTC)
NBSP = "\N{NO-BREAK SPACE}"


def prepare(engine: Engine) -> None:
    now = datetime.now(UTC)
    for metric, value in (("body.weight", "100"), ("body.body_fat", "31")):
        body.create(engine, USER, metric, MeasurementForm(value, "2020-06-01"), "2020-06-20", now)
    nutrition_plans.create(engine, USER, PlanForm(None, "2020-01-01", None, {"energy": "2200"}), now)
    run = exercises.create(engine, USER, ExerciseForm("Course", "cardio", "gym", energy_method="per_km"))
    session_id = sessions.start(engine, USER, None, "gym", START, UTC)
    row = sessions.pick(engine, USER, session_id, None, run).block
    assert row is not None
    sessions.confirm_set(
        engine, USER, session_id, row.id, "work", {"duration": "60:00", "distance": "8"}, START
    )
    sessions.close(engine, USER, session_id, START + timedelta(hours=1))


@pytest.fixture(scope="module")
def energy_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser
    yield from _served(tmp_path_factory.mktemp("energy"), prepare)


@pytest.fixture(params=[(w, s) for w in WIDTHS for s in SCHEMES], ids=lambda p: f"{p[0]}px-{p[1]}")
def watched(request: pytest.FixtureRequest, browser: Browser, energy_app: LiveApp) -> Iterator[Watched]:
    width, scheme = request.param
    context = paired(browser, energy_app, width, scheme)
    yield Watched(context.new_page(), energy_app.url, scheme)
    context.close()


@pytest.fixture
def phone(browser: Browser, energy_app: LiveApp) -> Iterator[Page]:
    context = paired(browser, energy_app, 360)
    yield context.new_page()
    context.close()


def test_the_day_panel_shows_remaining_burned_and_the_formula(phone: Page, energy_app: LiveApp) -> None:
    phone.goto(energy_app.url + f"/nutrition/{DAY}")
    phone.wait_for_load_state("load")
    panel = phone.locator("#jour-energie")
    expect(panel).to_contain_text("Katch-McArdle")
    text = panel.inner_text().replace(NBSP, "").replace("\u202f", "")
    assert "707" in text and "2907" in text
    phone.locator("#jour-energie summary").click()
    expect(phone.locator("#jour-energie .energy-how")).to_be_visible()


def test_the_override_is_saved_in_place_then_cleared(phone: Page, energy_app: LiveApp) -> None:
    phone.goto(energy_app.url + f"/nutrition/{DAY}")
    phone.locator("#jour-energie a[href^='/seances/']").click()
    phone.wait_for_load_state("load")
    section = phone.locator("#seance-energie")
    expect(section).to_contain_text("707")
    section.locator("summary").first.click()
    phone.locator("#energie-kcal").fill("650")
    section.get_by_role("button", name=TEXT("action.save")).click()
    expect(phone.locator("#seance-energie")).to_contain_text("557")
    expect(phone.locator("#seance-energie")).to_contain_text(TEXT("energy.source.device"))
    phone.locator("#seance-energie summary").first.click()  # the form is closed again after a save
    phone.locator("#seance-energie").get_by_role("button", name=TEXT("energy.clear")).click()
    expect(phone.locator("#seance-energie")).to_contain_text("707")


def test_the_pages_render_clean(watched: Watched, energy_app: LiveApp) -> None:
    page = watched.page
    page.goto(energy_app.url + f"/nutrition/{DAY}")
    page.wait_for_load_state("load")
    check_page(watched)
    page.locator("#jour-energie summary").click()
    check_page(watched)
    page.locator("#jour-energie a[href^='/seances/']").click()
    page.wait_for_load_state("load")
    check_page(watched)
    page.locator("#seance-energie summary").first.click()
    check_page(watched)
    page.goto(energy_app.url + "/exercices/nouveau")
    page.wait_for_load_state("load")
    page.locator("#energie-methode").select_option("met")
    expect(page.locator("#energie-met")).to_be_visible()
    check_page(watched)
