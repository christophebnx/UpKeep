"""G1 pages in real browsers (design note G1, UI design section 8): `/objectifs` with progress, a goal
page with its « Progression » section and `/` with the summary, at 360 and 1280 px, light and dark
(no overflow, no CSP error, no inline script or style, 48 px targets, no external resource), and the
section staying true after a goal is edited in place. Skipped when the engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from conftest import LiveApp, _served
from playwright.sync_api import Browser, Page, expect
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from test_food_log_pages import paired
from test_food_pages import INLINE, check_page
from test_pages import SCHEMES, WIDTHS, Watched

from upkeep.services import body, food_log, goals, nutrition_plans, sessions
from upkeep.services.body import MeasurementForm
from upkeep.services.food_log import EntryInput
from upkeep.services.goals import GoalForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import schema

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
    _log_days(engine, now, today)


def _log_days(engine: Engine, now: datetime, today: date) -> None:
    """Ten complete days of food and a weight goal started 15 days ago: N8 balance chart data."""
    with engine.begin() as connection:
        food = connection.execute(
            sa.insert(schema.food).values(
                user_id=USER,
                name="Plain",
                source="manual",
                created_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                energy=100,
            )
        ).inserted_primary_key[0]
        connection.execute(
            sa.update(schema.goal)
            .where(schema.goal.c.metric_key == "body.weight")
            .values(created_at=(now - timedelta(days=15)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        )
    for back in range(1, 11):
        day = today - timedelta(days=back)
        item = EntryInput("lunch", food, grams="1800", precision="weighed")
        food_log.add_entries(engine, USER, day, [item], now, today)
        food_log.set_complete(engine, USER, day, True, now, today)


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


OUTSIDE_SCROLLERS = """() => {
  const width = document.documentElement.clientWidth;
  return [...document.querySelectorAll("body *")]
    .filter((el) => !el.closest(".data-table__scroll"))
    .filter((el) => el.getBoundingClientRect().right > width + 0.5)
    .slice(0, 5)
    .map((el) => `${el.tagName}.${el.className}#${el.id}`);
}"""
"""N8: the day table is wider than a phone on purpose and scrolls inside its own wrapper, so the
element check skips the wrapper's content; the page itself must still not scroll (`assert_clean`)."""


INLINE_EXCEPT_CANVAS = INLINE.replace("[style]", "[style]:not(canvas)")
"""Chart.js sizes its own canvas through the CSSOM at runtime (allowed by the CSP, not in the HTML)."""


def check_goal_page(watched: Watched) -> None:
    check_page(watched, overflow=OUTSIDE_SCROLLERS, inline=INLINE_EXCEPT_CANVAS)


def test_the_pages_render_clean(watched: Watched, goals_app: LiveApp) -> None:
    page = watched.page
    for path in ("/objectifs", "/objectifs/1", "/objectifs/3", "/"):
        page.goto(goals_app.url + path)
        page.wait_for_load_state("load")
        check_goal_page(watched)
    page.goto(goals_app.url + "/objectifs/1")
    page.locator("details.goal-how summary").first.click()
    expect(page.locator("details.goal-how ul").first).to_be_visible()
    check_goal_page(watched)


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


def test_the_progression_section_follows_an_edit_without_reloading(phone: Page, goals_app: LiveApp) -> None:
    phone.goto(goals_app.url + "/objectifs/1")
    section = phone.locator("section[aria-labelledby='objectif-progression-titre']")
    expect(section).to_contain_text("15" + NBSP + "kg")
    phone.locator("#objectif-cible").fill("99")
    phone.get_by_role("button", name="Enregistrer").click()
    expect(phone.locator("#objectif-formulaire")).to_contain_text("Enregistr")
    expect(section).to_contain_text("1" + NBSP + "kg", timeout=2000)
    expect(section).not_to_contain_text("15" + NBSP + "kg", timeout=500)


def test_the_balance_chart_renders_without_horizontal_scroll(watched: Watched, goals_app: LiveApp) -> None:
    page = watched.page
    page.goto(goals_app.url + "/objectifs/1")
    section = page.locator("#objectif-bilan")
    expect(section).to_contain_text("Bilan")
    expect(section.locator("canvas[data-chart-src]")).to_have_attribute(
        "data-chart-state", "ready", timeout=5000
    )
    expect(section.locator("[data-chart-error]")).to_be_hidden()
    check_goal_page(watched)
    section.locator("details.chart-data summary").click()
    expect(section.locator("table.data-table")).to_be_visible()
    check_goal_page(watched)


def test_the_balance_chart_is_drawn_again_after_a_status_change(watched: Watched, goals_app: LiveApp) -> None:
    """R5: a status change swaps the balance section in; its new canvas is drawn without reload.
    The goal is reopened at the end (the app is shared by the module)."""
    page = watched.page
    page.goto(goals_app.url + "/objectifs/1")
    section = page.locator("#objectif-bilan")
    canvas = section.locator("canvas[data-chart-src]")
    expect(canvas).to_have_attribute("data-chart-state", "ready", timeout=5000)
    for button, next_button in (
        ("#objectif-atteint", "#objectif-rouvrir"),
        ("#objectif-rouvrir", "#objectif-atteint"),
    ):
        page.locator(button).click()
        expect(page.locator(next_button)).to_be_visible(timeout=5000)
        expect(canvas).to_have_attribute("data-chart-state", "ready", timeout=5000)
        expect(section.locator(".chart")).to_be_visible()
        expect(section.locator("[data-chart-error]")).to_be_hidden()
