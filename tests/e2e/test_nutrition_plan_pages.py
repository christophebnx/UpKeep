"""N4 plans and exclusions in real browsers (docs/ui-spec.md "N4 — "; roadmap N4 « Done when »):
a 2 200 kcal plan with a 50 g sugar cap created in the form, food logged from the day view shows
« restant » then the over-cap state; a refused food shows its warning and is logged anyway;
clean render of the new pages at 360 / 1280 px, light and dark (no foreign request, no CSP error,
no overflow, no inline script or style, 48 px targets). Skipped when the engine is not installed."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, date, datetime
from itertools import count
from zoneinfo import ZoneInfo

import pytest
from conftest import LiveApp, _served, pairing_code, settled
from playwright.sync_api import Browser, BrowserContext, Page, expect
from sqlalchemy.engine import Engine
from test_food_pages import check_page
from test_pages import SCHEMES, WIDTHS, Watched
from test_variables import WIDER_THAN_VIEWPORT

from upkeep.services import devices, exclusions, food_log, foods, nutrition_plans
from upkeep.services.exclusions import ExclusionForm
from upkeep.services.food_log import EntryInput
from upkeep.services.foods import FoodForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.web.app import CATALOG
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
USER = 1
NBSP = "\N{NO-BREAK SPACE}"
_DEVICES = count()


def today() -> date:
    return datetime.now(ZoneInfo("Europe/Brussels")).date()


def foods_for(engine: Engine) -> None:
    now = datetime.now(UTC)
    syrup = foods.create(
        engine, USER, FoodForm("Sirop d'érable", "as_sold", None, {"energy": "400", "sugars": "25"}), now
    )
    foods.add_portion(engine, USER, syrup, "une dose", "100")
    bacon = foods.create(engine, USER, FoodForm("Lardons fumés", "cooked", None, {"energy": "300"}), now)
    foods.add_portion(engine, USER, bacon, "une poignée", "50")


def with_plan_and_exclusions(engine: Engine) -> None:
    """The data of the render tests: both foods, a plan, a refused and a limited exclusion, and one
    logged entry of each food today so the panel and the tags have content."""
    foods_for(engine)
    now = datetime.now(UTC)
    nutrition_plans.create(
        engine, USER, PlanForm("Maintien", today().isoformat(), None, {"energy": "2200", "sugars": "50"}), now
    )
    every = {"energy": "1800", "protein": "110", "carbohydrate": "200", "sugars": "40", "fat": "60"}
    every |= {"saturated_fat": "18", "fibre": "28", "salt": "5"}
    nutrition_plans.create(engine, USER, PlanForm("Sèche", today().isoformat(), None, every), now)  # N5
    exclusions.create(engine, USER, ExclusionForm(None, "lardons", "refused"), now)
    exclusions.create(engine, USER, ExclusionForm(None, "sirop", "limited"), now)
    for name in ("Sirop d'érable", "Lardons fumés"):
        found = foods.search(engine, USER, name)[0].id
        food_log.add_entries(engine, USER, today(), [EntryInput("lunch", found, grams="100")], now, today())


@pytest.fixture(scope="module")
def flow_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    """An app with the foods only: the flow creates the plan and the exclusion through the pages."""
    del browser
    yield from _served(tmp_path_factory.mktemp("plans-flow"), foods_for)


@pytest.fixture(scope="module")
def overlap_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    """Two overlapping plans: « Maintien » (default, 2 200 kcal) and « Sèche » (1 800 kcal)."""
    del browser
    yield from _served(tmp_path_factory.mktemp("plans-overlap"), with_plan_and_exclusions)


@pytest.fixture(scope="module")
def render_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser
    yield from _served(tmp_path_factory.mktemp("plans-render"), with_plan_and_exclusions)


def paired(browser: Browser, app: LiveApp, width: int, scheme: str = "light") -> BrowserContext:
    token = devices.pair(app.engine, pairing_code(app, f"n4-{next(_DEVICES)}"), datetime.now(UTC)).token
    assert token is not None
    context = browser.new_context(viewport={"width": width, "height": 800}, color_scheme=scheme)  # type: ignore[arg-type]
    cookie = {
        "name": COOKIE_NAME,
        "value": token,
        "url": app.url + "/",
        "httpOnly": True,
        "sameSite": "Strict",
    }
    context.add_cookies([cookie])  # type: ignore[list-item]
    return context


@pytest.fixture(params=[(w, s) for w in WIDTHS for s in SCHEMES], ids=lambda p: f"{p[0]}px-{p[1]}")
def watched(request: pytest.FixtureRequest, browser: Browser, render_app: LiveApp) -> Iterator[Watched]:
    width, scheme = request.param
    context = paired(browser, render_app, width, scheme)
    yield Watched(context.new_page(), render_app.url, scheme)
    context.close()


@pytest.fixture
def phone(browser: Browser, flow_app: LiveApp) -> Iterator[Page]:
    context = paired(browser, flow_app, 360)
    yield context.new_page()
    context.close()


def search(page: Page, meal: str, text: str, food: str) -> None:
    """Open the add panel of `meal`, wait until it has settled (its search trigger bound), search."""
    page.locator(f"#ajouter-{meal}").click()
    settled(page.locator(f"#recherche-{meal}"))
    expect(page.locator(f"#ajout-{meal}-titre")).to_be_focused()
    page.locator(f"#recherche-{meal}").fill(text)
    expect(page.locator(f"#resultats-{meal} .add-panel__recent")).to_have_count(0)  # the search ran
    settled(
        page.locator(f"#resultats-{meal}").get_by_role(
            "button", name=re.compile(f"Ajouter {re.escape(food)}")
        )
    )


def row(page: Page, key: str):
    return page.locator(
        f"#jour-plan li.plan-row:has(.plan-row__label:text-is('{TEXT('plan.nutrient.' + key)}'))"
    )


def test_plan_form_then_remaining_then_over_cap_then_a_refused_food_warns_without_blocking(
    phone: Page, flow_app: LiveApp
) -> None:
    # criterion 1: create the plan in the form
    phone.goto(flow_app.url + "/plans/nouveau")
    phone.wait_for_load_state("load")
    phone.locator("#plan-cible-energy").fill("2200")
    phone.locator("#plan-cible-sugars").fill("50")
    phone.get_by_role("button", name=TEXT("plan.create")).click()
    expect(phone).to_have_url(re.compile(r"/plans/\d+$"))
    # the day view shows « restant »
    phone.goto(flow_app.url + "/nutrition")
    phone.wait_for_load_state("load")
    expect(phone.locator("#jour-plan")).to_contain_text("2200")
    search(phone, "lunch", "sirop", "Sirop d'érable")
    phone.get_by_role("button", name="Ajouter Sirop d'érable, une dose, déjeuner").click()
    expect(phone.locator("#repas-lunch")).to_contain_text("Sirop d'érable")
    expect(row(phone, "energy")).to_contain_text(TEXT("judgement.remaining", amount="").split(":")[0])
    expect(row(phone, "energy")).to_have_attribute("data-state", "remaining")
    expect(row(phone, "sugars")).to_have_attribute("data-state", "under_cap")
    # two more doses: 75 g of sugars, over the 50 g cap
    for _ in range(2):
        search(phone, "lunch", "sirop", "Sirop d'érable")
        phone.get_by_role("button", name="Ajouter Sirop d'érable, une dose, déjeuner").click()
    over = row(phone, "sugars")
    expect(over).to_have_attribute("data-state", "over_cap")
    expect(over).to_contain_text(TEXT("judgement.over_cap", amount="").split(":")[0])
    expect(row(phone, "energy")).to_have_attribute("data-state", "remaining")  # 1 200 of 2 200
    # criterion 3: refuse « lardons » through the exclusions page
    phone.goto(flow_app.url + "/exclusions")
    phone.wait_for_load_state("load")
    phone.locator("#exclusion-mot").fill("lardons")
    phone.locator("#exclusion-type-refused").check()
    phone.get_by_role("button", name=TEXT("exclusions.add_term")).click()
    expect(phone.locator("#exclusions-liste")).to_contain_text("lardons")
    phone.goto(flow_app.url + "/nutrition")
    phone.wait_for_load_state("load")
    search(phone, "dinner", "lardons", "Lardons fumés")
    refused_chip = phone.get_by_role("button", name=re.compile("Ajouter Lardons fumés"))
    expect(refused_chip).to_be_visible()
    expect(phone.locator("#resultats-dinner")).to_contain_text(TEXT("exclusion_kind.refused"))
    refused_chip.click()  # not blocked
    expect(phone.locator("#repas-dinner")).to_contain_text("Lardons fumés")
    expect(phone.locator("#repas-dinner")).to_contain_text(TEXT("exclusion_kind.refused"))
    expect(phone.locator("#annonce")).to_contain_text(TEXT("food_log.added_excluded.refused"))
    expect(row(phone, "energy")).to_contain_text("1350")  # the refused food is counted: 1 200 + 150


def test_a_past_day_without_a_plan_says_so(phone: Page, flow_app: LiveApp) -> None:
    phone.goto(flow_app.url + "/nutrition/2020-06-15")
    expect(phone.locator("#jour-plan")).to_contain_text(TEXT("plan.none_day"))
    phone.get_by_role("link", name=TEXT("plan.define")).click()
    expect(phone.locator("#plan-debut")).to_have_value("2020-06-15")


@pytest.mark.parametrize(
    "path", ["/plans", "/plans/nouveau", "/plans/1", "/exclusions", "/nutrition", "/objectifs"]
)
def test_the_n4_pages_render_clean(watched: Watched, render_app: LiveApp, path: str) -> None:
    page = watched.page
    page.goto(render_app.url + path)
    page.wait_for_load_state("load")
    check_page(watched)
    if path == "/nutrition":
        expect(page.locator("#jour-plan")).to_contain_text("Maintien")
        expect(page.locator("#plan-affiche")).to_be_visible()
        expect(page.locator("#jour-plan .plan-bar")).to_have_count(2)  # Maintien: energy, sugars
        for bar in page.locator("#jour-plan .plan-bar__fill").all():
            assert bar.bounding_box() is not None
        expect(page.locator("#repas-lunch")).to_contain_text(TEXT("exclusion_kind.refused"))
    if path == "/exclusions":
        page.locator("#exclusion-recherche").fill("sirop")
        expect(page.locator("#exclusion-resultats")).to_contain_text("Sirop")
        check_page(watched)


def test_the_select_swaps_the_panel_keeps_focus_and_the_choice_after_a_write(
    browser: Browser, overlap_app: LiveApp
) -> None:
    context = paired(browser, overlap_app, 360)
    page = context.new_page()
    page.goto(overlap_app.url + "/nutrition")
    page.wait_for_load_state("load")
    select = page.locator("#plan-affiche")
    settled(select)
    expect(select.locator("option")).to_have_count(2)
    select.select_option(label="Sèche")
    expect(page.locator("#jour-plan")).to_contain_text(TEXT("plan.shown_notice", title="Maintien"))
    expect(page.locator("#plan-affiche")).to_be_focused()
    expect(page.locator("#jour-plan .plan-bar")).to_have_count(8)
    assert page.evaluate(WIDER_THAN_VIEWPORT) == []
    expect(page).to_have_url(re.compile(r"/nutrition/\d{4}-\d{2}-\d{2}\?plan=\d+$"))
    expect(page.locator("#annonce")).to_contain_text(TEXT("plan.shown_announced", title="Sèche"))
    search(page, "lunch", "lardons", "Lardons fumés")
    page.get_by_role("button", name=re.compile("Ajouter Lardons fumés")).click()
    expect(page.locator("#repas-lunch")).to_contain_text("Lardons fumés")
    expect(page.locator("#plan-affiche option:checked")).to_have_text("Sèche")
    expect(page.locator("#jour-plan")).to_contain_text("1800")
    context.close()
