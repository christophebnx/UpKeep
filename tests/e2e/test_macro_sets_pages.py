"""N9 saved macro sets in real browsers (docs/ui-spec.md "N9 — "): create a set, log it on a day in
two taps at 360 px with the totals updated in place, the count form (stepper to 2, live result),
« Enregistrer comme plat » from the quick form, clean render of the pages at 360 / 1280 px light and
dark (no foreign request, no overflow, no inline script or style, 48 px targets)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from conftest import LiveApp, _served, settled
from playwright.sync_api import Browser, Page, expect
from test_food_log_pages import MARK, STILL_THERE, energy_total, paired
from test_food_pages import check_page
from test_pages import SCHEMES, WIDTHS, Watched

from upkeep.services import macro_sets
from upkeep.services.macro_sets import MacroSetForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
NBSP = "\N{NO-BREAK SPACE}"
NNBSP = "\N{NARROW NO-BREAK SPACE}"
PIZZA = "Pizza 4 fromages"


@pytest.fixture(scope="module")
def sets_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    """A live app with one saved set (a name is unique, flows log entries): one per module and engine."""
    del browser

    def prepare(engine: sa.Engine) -> None:
        form = MacroSetForm("Kebab", {"energy": "850", "protein": "40", "carbohydrate": "70", "fat": "45"})
        macro_sets.create(engine, 1, form, datetime.now(UTC))

    yield from _served(tmp_path_factory.mktemp("sets"), prepare)


@pytest.fixture(params=[(w, s) for w in WIDTHS for s in SCHEMES], ids=lambda p: f"{p[0]}px-{p[1]}")
def watched(request: pytest.FixtureRequest, browser: Browser, sets_app: LiveApp) -> Iterator[Watched]:
    width, scheme = request.param
    context = paired(browser, sets_app, width, scheme)
    yield Watched(context.new_page(), sets_app.url, scheme)
    context.close()


@pytest.fixture
def phone(browser: Browser, sets_app: LiveApp) -> Iterator[Page]:
    context = paired(browser, sets_app, 360)
    yield context.new_page()
    context.close()


def logged(app: LiveApp) -> list[tuple[str | None, int, int | None]]:
    with app.engine.connect() as connection:
        rows = connection.execute(
            sa.select(
                schema.quick_entry.c.label, schema.quick_entry.c.energy, schema.quick_entry.c.macro_set_count
            ).order_by(schema.quick_entry.c.id)
        )
        return [tuple(row) for row in rows]  # type: ignore[misc]


def test_create_a_set_then_log_it_in_two_taps(phone: Page, sets_app: LiveApp) -> None:
    phone.goto(sets_app.url + "/plats/nouveau")
    phone.wait_for_load_state("load")
    phone.locator("#plat-nom").fill(PIZZA)
    phone.locator("#plat-energie").fill("1100")
    phone.locator("#plat-proteines").fill("45")
    phone.get_by_role("button", name=TEXT("macro_sets.create")).click()
    expect(phone.locator("h1")).to_contain_text(PIZZA)
    phone.goto(sets_app.url + "/nutrition")
    phone.wait_for_load_state("load")
    before = int(energy_total(phone).split()[0].replace(NNBSP, "") or 0) if logged(sets_app) else 0
    phone.evaluate(MARK)
    phone.locator("#ajouter-lunch").click()  # tap 1
    chip = phone.get_by_role("button", name=f"Ajouter 1 \N{MULTIPLICATION SIGN} {PIZZA} au déjeuner")
    settled(chip)
    expect(phone.locator("#resultats-lunch")).to_contain_text("Plats enregistrés")
    chip.click()  # tap 2
    expect(phone.locator("#repas-lunch")).to_contain_text(PIZZA)
    expect(phone.locator("dl.totals .totals__row--energy dd")).to_contain_text(f"1{NNBSP}100")
    assert phone.evaluate(STILL_THERE) == "same document"
    assert logged(sets_app)[-1] == (PIZZA, 1100, 100)
    assert before == 0
    expect(phone.locator("#ajouter-lunch")).to_be_focused()


def test_the_count_form_steps_to_two_and_adds(phone: Page, sets_app: LiveApp) -> None:
    phone.goto(sets_app.url + "/nutrition")
    phone.wait_for_load_state("load")
    phone.evaluate(MARK)
    phone.locator("#ajouter-dinner").click()
    name = phone.get_by_role("button", name=TEXT("food_log.set_pick_aria", name="Kebab"))
    settled(name)
    name.click()
    count = phone.locator("#plat-dinner-nombre")
    settled(count)
    expect(count).to_have_value("1")
    phone.locator("#plat-dinner-nombre-plus").click()
    expect(count).to_have_value("1,5")
    settled(count)
    phone.locator("#plat-dinner-nombre-plus").click()
    expect(count).to_have_value("2")
    expect(phone.locator(".quantity__result")).to_contain_text(f"1{NNBSP}700")
    settled(count)
    phone.locator("#plat-dinner-formulaire").get_by_role("button", name=TEXT("action.add")).click()
    expect(phone.locator("#repas-dinner")).to_contain_text("2 \N{MULTIPLICATION SIGN} Kebab")
    assert phone.evaluate(STILL_THERE) == "same document"
    assert logged(sets_app)[-1] == ("Kebab", 1700, 200)


def test_a_quick_entry_saved_as_a_set_is_found_in_the_panel(phone: Page, sets_app: LiveApp) -> None:
    phone.goto(sets_app.url + "/nutrition")
    phone.wait_for_load_state("load")
    phone.locator("#ajouter-snack").click()
    opener = phone.locator("#rapide-snack-ouvrir")
    settled(opener)
    opener.click()
    energy = phone.locator("#rapide-snack-energie")
    settled(energy)
    energy.fill("600")
    phone.locator("#rapide-snack-libelle").fill("Sandwich resto")
    phone.locator("#rapide-snack-plat").check()
    phone.locator("#rapide-snack-confirmer").click()
    expect(phone.locator("#repas-snack")).to_contain_text("Sandwich resto")
    phone.locator("#ajouter-lunch").click()
    settled(phone.locator("#recherche-lunch"))
    phone.locator("#recherche-lunch").fill("sandwich")
    expect(phone.locator("#resultats-lunch")).to_contain_text("Sandwich resto")
    expect(phone.locator("#resultats-lunch")).to_contain_text(TEXT("food_log.tag_set"))


def test_the_set_pages_and_the_panel_render_clean(watched: Watched, sets_app: LiveApp) -> None:
    page = watched.page
    for path in ("/plats", "/plats/nouveau", "/plats/1", "/plats?archives=1"):
        page.goto(sets_app.url + path)
        page.wait_for_load_state("load")
        check_page(watched)
    page.goto(sets_app.url + "/nutrition")
    page.wait_for_load_state("load")
    page.locator("#ajouter-breakfast").click()
    settled(page.locator("#recherche-breakfast"))
    expect(page.locator("#resultats-breakfast")).to_contain_text("Kebab")
    check_page(watched)
    page.get_by_role("button", name=TEXT("food_log.set_pick_aria", name="Kebab")).click()
    settled(page.locator("#plat-breakfast-nombre"))
    check_page(watched)
