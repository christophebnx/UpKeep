"""G1 pages in real browsers (design note G1, UI design section 8): `/objectifs` with progress, a goal
page with its « Progression » section and `/` with the summary, at 360 and 1280 px, light and dark
(no overflow, no CSP error, no inline script or style, 48 px targets, no external resource), and the
section staying true after a goal is edited in place. Skipped when the engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from conftest import LiveApp, _served
from playwright.sync_api import Browser, Page, expect
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from test_food_log_pages import paired
from test_food_pages import check_page
from test_pages import SCHEMES, WIDTHS, Watched

from upkeep.services import body, goals, nutrition_plans, sessions
from upkeep.services.body import MeasurementForm
from upkeep.services.goals import GoalForm
from upkeep.services.nutrition_plans import PlanForm

pytestmark = pytest.mark.browser
USER = 1
NBSP = "\N{NO-BREAK SPACE}"


def prepare(engine: Engine) -> None:
    now = datetime.now(UTC)
    today = date.today()
    ids = build_catalog(engine, with_templates=False)
    for back in range(20):
        day = (today - timedelta(days=back)).isoformat()
        body.create(engine, USER, "body.weight", MeasurementForm("100", day), today.isoformat(), now)
    stamp = (today - timedelta(days=30)).isoformat()
    body.create(engine, USER, "body.body_fat", MeasurementForm("31", stamp), today.isoformat(), now)
    plan = PlanForm(None, (today - timedelta(days=60)).isoformat(), None, {"energy": "1700"})
    nutrition_plans.create(engine, USER, plan, now)
    started = now - timedelta(days=3)
    session_id = sessions.start(engine, USER, None, "gym", started, UTC)
    row = sessions.pick(engine, USER, session_id, None, ids["course_exterieure"]).block
    assert row is not None
    values = {"duration": "1:01:40", "distance": "10"}
    sessions.confirm_set(engine, USER, session_id, row.id, "work", values, started)
    sessions.close(engine, USER, session_id, started + timedelta(hours=1))
    for metric, form in (
        ("body.weight", GoalForm("at_most", "85", None, None, (today + timedelta(days=200)).isoformat())),
        ("performance.best_pace", GoalForm(None, "6:00", ids["course_exterieure"], "10")),
        ("performance.e1rm", GoalForm(None, "100", ids["developpe_couche_barre"])),
    ):
        goals.create(engine, USER, metric, form, today.isoformat(), now)


@pytest.fixture(scope="module")
def goals_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser
    yield from _served(tmp_path_factory.mktemp("goals"), prepare)


@pytest.fixture(params=[(w, s) for w in WIDTHS for s in SCHEMES], ids=lambda p: f"{p[0]}px-{p[1]}")
def watched(request: pytest.FixtureRequest, browser: Browser, goals_app: LiveApp) -> Iterator[Watched]:
    width, scheme = request.param
    context = paired(browser, goals_app, width, scheme)
    yield Watched(context.new_page(), goals_app.url, scheme)
    context.close()


@pytest.fixture
def phone(browser: Browser, goals_app: LiveApp) -> Iterator[Page]:
    context = paired(browser, goals_app, 360)
    yield context.new_page()
    context.close()


def test_the_pages_render_clean(watched: Watched, goals_app: LiveApp) -> None:
    page = watched.page
    for path in ("/objectifs", "/objectifs/1", "/objectifs/3", "/"):
        page.goto(goals_app.url + path)
        page.wait_for_load_state("load")
        check_page(watched)
    page.goto(goals_app.url + "/objectifs/1")
    page.locator("details.goal-how summary").click()
    expect(page.locator("details.goal-how ul")).to_be_visible()
    check_page(watched)


def test_the_list_and_the_home_show_progress_and_the_start_block_stays_first(
    phone: Page, goals_app: LiveApp
) -> None:
    phone.goto(goals_app.url + "/objectifs")
    rows = phone.locator("a.row--goal")
    expect(rows.first).to_contain_text("100" + NBSP + "kg")
    expect(rows.first).to_contain_text("15" + NBSP + "kg")
    expect(phone.locator("a.row--goal", has_text="/km")).to_contain_text("0:10")
    phone.goto(goals_app.url + "/")
    summary = phone.locator("section", has_text="Mes objectifs").first
    expect(summary).to_be_visible()
    start = phone.locator("h1").first.bounding_box()
    heading = phone.get_by_role("heading", name="Mes objectifs").bounding_box()
    assert start is not None and heading is not None and start["y"] < heading["y"]


@pytest.mark.xfail(
    strict=True,
    reason="BUG G1: PATCH /objectifs/{id} swaps only the form, the Progression section keeps the old target",
)
def test_the_progression_section_follows_an_edit_without_reloading(phone: Page, goals_app: LiveApp) -> None:
    phone.goto(goals_app.url + "/objectifs/1")
    section = phone.locator("section[aria-labelledby='objectif-progression-titre']")
    expect(section).to_contain_text("15" + NBSP + "kg")
    phone.locator("#objectif-cible").fill("99")
    phone.get_by_role("button", name="Enregistrer").click()
    expect(phone.locator("#objectif-formulaire")).to_contain_text("Enregistr")
    expect(section).to_contain_text("1" + NBSP + "kg", timeout=2000)
    expect(section).not_to_contain_text("15" + NBSP + "kg", timeout=500)
