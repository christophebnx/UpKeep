"""N3 day view and recipes in real browsers (docs/ui-spec.md "N3 — "; roadmap N3 « Done when »):
« un bol de lentilles cuites » logged in two taps from the day view with the totals updated in
place (no navigation, no keyboard) at 360 px, the search path, the recipe page and the ingredient
form, clean render at 360 / 1280 px light and dark (no foreign request, no CSP error, no overflow,
no inline script or style, 48 px targets). Skipped when the browser engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from itertools import count
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from conftest import LiveApp, _served, pairing_code, settled
from playwright.sync_api import Browser, BrowserContext, Page, expect
from sqlalchemy.engine import Engine
from test_food_pages import check_page
from test_pages import SCHEMES, WIDTHS, Watched
from test_variables import WIDER_THAN_VIEWPORT, assert_clean  # noqa: F401

from upkeep.services import devices, food_log, foods, recipes
from upkeep.services.food_log import EntryInput
from upkeep.services.foods import FoodForm
from upkeep.services.recipes import RecipeForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
USER = 1
NBSP = "\N{NO-BREAK SPACE}"
LENTILS = "Lentilles vertes, cuites"
OTHER_DAY = "2020-06-15"
_DEVICES = count()


def today() -> date:
    return datetime.now(ZoneInfo("Europe/Brussels")).date()


def prepare(engine: Engine) -> None:
    """Cooked lentils with « un bol » = 200 g, eggs eaten at breakfast today (the prior entry), a
    recipe, and the lentils eaten on a past day."""
    now = datetime.now(UTC)
    lentils = foods.create(
        engine, USER, FoodForm(LENTILS, "cooked", None, {"energy": "116", "protein": "8,9"}), now
    )
    foods.add_portion(engine, USER, lentils, "un bol", "200")
    eggs = foods.create(
        engine, USER, FoodForm("Oeufs durs", "cooked", None, {"energy": "155", "protein": "13"}), now
    )
    foods.add_portion(engine, USER, eggs, "un oeuf", "50")
    food_log.add_entries(engine, USER, today(), [EntryInput("breakfast", eggs, grams="100")], now, today())
    food_log.add_entries(
        engine, USER, date.fromisoformat(OTHER_DAY), [EntryInput("lunch", lentils, grams="150")], now, today()
    )
    bolo = recipes.create(engine, USER, RecipeForm("Bolognaise maison", "4", None), now)
    recipes.add_item(engine, USER, bolo, lentils, "400")
    recipes.add_item(engine, USER, bolo, eggs, "100")


@pytest.fixture(scope="module")
def food_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    """A live app with the N3 data, one per module and browser engine (the flows log entries)."""
    del browser
    yield from _served(tmp_path_factory.mktemp("foodlog"), prepare)


def paired(browser: Browser, app: LiveApp, width: int, scheme: str = "light") -> BrowserContext:
    token = devices.pair(app.engine, pairing_code(app, f"n3-{next(_DEVICES)}"), datetime.now(UTC)).token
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
def watched(request: pytest.FixtureRequest, browser: Browser, food_app: LiveApp) -> Iterator[Watched]:
    width, scheme = request.param
    context = paired(browser, food_app, width, scheme)
    yield Watched(context.new_page(), food_app.url, scheme)
    context.close()


@pytest.fixture
def phone(browser: Browser, food_app: LiveApp) -> Iterator[Page]:
    context = paired(browser, food_app, 360)
    yield context.new_page()
    context.close()


def energy_total(page: Page) -> str:
    return page.locator("dl.totals .totals__row--energy dd").inner_text().replace(NBSP, " ")


MARK = "() => { window.__n3 = 'same document'; }"
STILL_THERE = "() => window.__n3"
ON_TEXT_FIELD = "() => ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)"


def test_the_lentil_bowl_is_two_taps_from_the_day_view_with_totals_in_place(
    phone: Page, food_app: LiveApp
) -> None:
    phone.goto(food_app.url + "/nutrition")
    phone.wait_for_load_state("load")  # htmx has processed the page before the first tap
    assert energy_total(phone) == "155 kcal"  # the prior entry: 100 g of eggs
    phone.evaluate(MARK)
    phone.locator("#ajouter-lunch").click()  # tap 1
    chip = phone.get_by_role("button", name=f"Ajouter {LENTILS}, un bol, déjeuner")
    settled(chip)
    assert phone.evaluate(ON_TEXT_FIELD) is False  # no keyboard opens in the nominal case
    chip.click()  # tap 2
    expect(phone.locator("#repas-lunch")).to_contain_text("un bol · 200" + NBSP + "g")
    expect(phone.locator("#repas-lunch")).to_contain_text("232" + NBSP + "kcal")
    expect(phone.locator("dl.totals .totals__row--energy dd")).to_contain_text("387")  # 155 + 232, in place
    assert phone.evaluate(STILL_THERE) == "same document"  # no navigation, no reload
    with food_app.engine.connect() as connection:  # the chip logs one portion: count 1 (N6, D-314)
        stored = connection.execute(
            sa.select(schema.food_entry.c.grams, schema.food_entry.c.portion_count).where(
                schema.food_entry.c.meal == "lunch", schema.food_entry.c.local_date == today().isoformat()
            )
        ).all()
    assert [tuple(row) for row in stored][:1] == [(200, 100)]
    expect(phone.locator("#annonce")).to_contain_text(LENTILS)
    expect(phone.locator("#ajouter-lunch")).to_be_focused()  # the add button comes back with the focus
    assert phone.evaluate(ON_TEXT_FIELD) is False


def test_search_then_chip_and_the_quantity_form_are_within_three_taps(phone: Page, food_app: LiveApp) -> None:
    phone.goto(food_app.url + "/nutrition")
    phone.wait_for_load_state("load")
    before = int(energy_total(phone).split()[0])
    phone.evaluate(MARK)
    phone.locator("#ajouter-snack").click()  # tap 1
    settled(phone.locator("#recherche-snack"))
    phone.locator("#recherche-snack").fill("oeuf")  # typing is not a tap
    expect(phone.locator("#resultats-snack .add-panel__recent")).to_have_count(0)  # the search ran
    chip = phone.get_by_role("button", name="Ajouter Oeufs durs, un oeuf, collation")
    settled(chip)
    chip.click()  # tap 2
    expect(phone.locator("#repas-snack")).to_contain_text("un oeuf · 50" + NBSP + "g")
    expect(phone.locator("dl.totals .totals__row--energy dd")).to_contain_text(str(before + 78))
    # name, stepper, « Ajouter »: 3 taps with one stepper tap more
    phone.locator("#ajouter-dinner").click()
    name = phone.get_by_role("button", name="Lentilles vertes, cuites").first
    settled(name)
    name.click()  # name opens the form
    grams = phone.locator("#saisie-dinner-grammes")
    settled(grams)
    expect(grams).to_have_value("100")
    phone.locator("#saisie-dinner-grammes-plus").click()  # one stepper tap more: 110 g
    expect(grams).to_have_value("110")
    settled(grams)
    phone.locator("#saisie-dinner-formulaire").get_by_role("button", name=TEXT("action.add")).click()
    expect(phone.locator("#repas-dinner")).to_contain_text("110" + NBSP + "g")
    assert phone.evaluate(STILL_THERE) == "same document"


def test_a_past_day_shows_its_entry_and_the_totals_follow_the_date(phone: Page, food_app: LiveApp) -> None:
    phone.goto(food_app.url + f"/nutrition/{OTHER_DAY}")
    expect(phone.locator("#repas-lunch")).to_contain_text(LENTILS)
    assert energy_total(phone) == "174 kcal"  # 150 g at 116
    assert phone.locator("#ajouter-lunch").count() == 1


def test_the_day_view_renders_clean(watched: Watched, food_app: LiveApp) -> None:
    page = watched.page
    page.goto(food_app.url + "/nutrition")
    page.wait_for_load_state("load")
    check_page(watched)
    page.locator("#ajouter-lunch").click()
    settled(page.locator("#recherche-lunch"))
    check_page(watched)
    page.locator("#recherche-lunch").fill("lent")
    expect(page.locator("#resultats-lunch .add-panel__recent")).to_have_count(0)  # the search ran
    settled(page.get_by_role("button", name=f"Ajouter {LENTILS}, un bol, déjeuner"))
    check_page(watched)
    page.locator("#fermer-lunch").click()
    page.locator("#repas-breakfast summary.entry__summary").click()
    expect(page.locator("#repas-breakfast form.entry-form")).to_be_visible()
    check_page(watched)
    page.goto(food_app.url + "/nutrition?repas=dinner")
    check_page(watched)


def test_recipe_pages_render_clean_and_ingredients_update_in_place(
    watched: Watched, food_app: LiveApp
) -> None:
    page = watched.page
    page.goto(food_app.url + "/recettes")
    page.wait_for_load_state("load")
    check_page(watched)
    page.get_by_role("link", name="Bolognaise maison").first.click()
    page.wait_for_load_state("load")
    check_page(watched)
    nutrients = page.locator("#recette-valeurs")
    expect(nutrients).to_be_visible()
    before = nutrients.inner_text()
    extra = (
        f"Pain complet {next(_DEVICES)}"  # one new ingredient per run: the app is shared by the four renders
    )
    foods.create(
        food_app.engine,
        USER,
        FoodForm(extra, "as_sold", None, {"energy": "250", "protein": "9"}),
        datetime.now(UTC),
    )
    page.evaluate(MARK)
    page.locator("#ingredient-recherche").fill(extra)
    form = page.locator("form.ingredient-form").first
    expect(form).to_be_visible()
    form.locator("input[name=grams]").fill("100")
    form.get_by_role("button", name=TEXT("action.add")).click()
    expect(page.locator("#recette-ingredients")).to_contain_text(extra)
    assert page.evaluate(STILL_THERE) == "same document"
    expect(nutrients).not_to_have_text(before)  # the values are refreshed out of band
    check_page(watched)
    page.goto(food_app.url + "/recettes/nouvelle")
    check_page(watched)


# --- N5 quick entry (roadmap N5 « Done when »: two taps from the day view)


def test_a_quick_entry_is_two_taps_then_typing_with_totals_in_place(phone: Page, food_app: LiveApp) -> None:
    phone.goto(food_app.url + "/nutrition")
    phone.wait_for_load_state("load")
    before = int(energy_total(phone).split()[0].replace(NBSP, "").replace("\u202f", ""))
    phone.evaluate(MARK)
    phone.locator("#ajouter-lunch").click()  # tap 1
    quick = phone.locator("#rapide-lunch-ouvrir")
    settled(quick)
    quick.click()  # tap 2
    energy = phone.locator("#rapide-lunch-energie")
    expect(energy).to_be_visible()
    expect(energy).to_be_focused()
    phone.keyboard.type("850")
    phone.locator("#rapide-lunch-proteines").fill("40")
    phone.locator("#rapide-lunch-glucides").fill("90")
    phone.locator("#rapide-lunch-lipides").fill("30")
    phone.locator("#rapide-lunch-libelle").fill("Resto midi")
    phone.locator("#rapide-lunch-confirmer").click()
    expect(phone.locator("#repas-lunch")).to_contain_text("Resto midi")
    expect(phone.locator("#repas-lunch")).to_contain_text(f"P 40{NBSP}g")
    expect(phone.locator("dl.totals .totals__row--energy dd")).to_contain_text(str(before + 850)[-3:])
    assert phone.evaluate(STILL_THERE) == "same document"  # no navigation
    expect(phone.locator("#annonce")).to_contain_text("Resto midi")


def test_a_refused_quick_entry_keeps_the_values_and_focuses_the_first_invalid_field(
    phone: Page, food_app: LiveApp
) -> None:
    phone.goto(food_app.url + "/nutrition")
    phone.wait_for_load_state("load")
    phone.locator("#ajouter-snack").click()
    settled(phone.locator("#rapide-snack-ouvrir"))
    phone.locator("#rapide-snack-ouvrir").click()
    settled(phone.locator("#rapide-snack-energie"))
    phone.locator("#rapide-snack-energie").fill("50 000")
    phone.locator("#rapide-snack-proteines").fill("12")
    phone.locator("#rapide-snack-confirmer").click()
    expect(phone.locator("#rapide-snack-formulaire .field__error").first).to_contain_text("5\u202f000 kcal")
    expect(phone.locator("#rapide-snack-energie")).to_have_value("50 000")
    expect(phone.locator("#rapide-snack-proteines")).to_have_value("12")
    expect(phone.locator("#rapide-snack-energie")).to_be_focused()


def test_the_quick_form_renders_clean(watched: Watched, food_app: LiveApp) -> None:
    page = watched.page
    page.goto(food_app.url + "/nutrition")
    page.wait_for_load_state("load")
    page.locator("#ajouter-dinner").click()
    settled(page.locator("#rapide-dinner-ouvrir"))
    page.locator("#rapide-dinner-ouvrir").click()
    settled(page.locator("#rapide-dinner-energie"))
    check_page(watched)
    page.locator("#rapide-dinner-formulaire summary").click()  # « Autres nutriments »
    check_page(watched)
    page.locator("#rapide-dinner-energie").fill("600")
    page.locator("#rapide-dinner-confirmer").click()
    expect(page.locator("#repas-dinner")).to_contain_text("Saisie rapide")
    expect(page.locator(".htmx-added, .htmx-settling")).to_have_count(0)  # the meal swap settled
    check_page(watched)
    # the edit form loads on « toggle once », a trigger bound when the swap above settled
    page.locator("#repas-dinner details[id^='rapide-'] summary").last.click()
    expect(page.locator("#repas-dinner form.quick-form")).to_be_visible()
    check_page(watched)


def test_two_bowls_by_count_at_360_px_read_2_times_a_bowl_without_horizontal_scroll(
    phone: Page, food_app: LiveApp
) -> None:
    """N6: name, « un bol », « + » twice (1 → 2), save: « 2 x un bol · 400 g »; steppers 48 px."""
    phone.goto(food_app.url + "/nutrition")
    phone.wait_for_load_state("load")
    phone.evaluate(MARK)
    phone.locator("#ajouter-breakfast").click()
    name = phone.get_by_role("button", name=LENTILS).first
    settled(name)
    name.click()
    form = phone.locator("#saisie-breakfast-formulaire")
    settled(form)
    form.get_by_text("un bol · 200" + NBSP + "g").click()  # the chip: count mode, starting at 1
    count = phone.locator("#saisie-breakfast-nombre")
    settled(count)
    expect(count).to_have_value("1")
    expect(phone.locator(".quantity__result")).to_contain_text("200" + NBSP + "g")
    plus = phone.locator("#saisie-breakfast-nombre-plus")
    plus.click()
    expect(count).to_have_value("1,5")
    settled(count)
    phone.locator("#saisie-breakfast-nombre-plus").click()
    expect(count).to_have_value("2")
    settled(count)
    for button in ("#saisie-breakfast-nombre-plus", "#saisie-breakfast-nombre-moins"):
        box = phone.locator(button).bounding_box()
        assert box is not None and box["width"] >= 48 and box["height"] >= 48
    expect(phone.locator(".quantity__result")).to_contain_text("400" + NBSP + "g")
    form.get_by_role("button", name=TEXT("action.add")).click()
    expect(phone.locator("#repas-breakfast")).to_contain_text("2 \u00d7 un bol · 400" + NBSP + "g")
    assert phone.evaluate(STILL_THERE) == "same document"
    with food_app.engine.connect() as connection:
        row = connection.execute(
            sa.select(schema.food_entry.c.grams, schema.food_entry.c.portion_count).where(
                schema.food_entry.c.meal == "breakfast", schema.food_entry.c.grams == 400
            )
        ).one()
    assert tuple(row) == (400, 200)
    overflow = phone.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert overflow <= 0


# --- moving an entry to an earlier meal (fix R6: the target meal showed it only after a reload)

MOVE_DAY = "2020-07-02"


def _food_id(engine: Engine, name: str) -> int:
    with engine.connect() as connection:
        found = connection.execute(sa.select(schema.food.c.id).where(schema.food.c.name == name))
        return int(found.scalar_one())


@pytest.mark.parametrize(("source", "target"), [("lunch", "breakfast"), ("breakfast", "dinner")])
def test_an_entry_moved_to_another_meal_shows_in_the_target_meal_in_place(
    phone: Page, food_app: LiveApp, source: str, target: str
) -> None:
    """The edit form's « Repas » select moves the entry: it leaves the old meal and shows in the
    new one, earlier or later in the day, without a reload."""
    day = date.fromisoformat(MOVE_DAY)
    lentils = _food_id(food_app.engine, LENTILS)
    entry_id = food_log.add_entries(
        food_app.engine, USER, day, [EntryInput(source, lentils, grams="120")], datetime.now(UTC), today()
    )[0]
    phone.goto(food_app.url + f"/nutrition/{MOVE_DAY}")
    phone.wait_for_load_state("load")
    phone.evaluate(MARK)
    phone.locator(f"#entree-{entry_id} summary").click()
    select = phone.locator(f"#entree-{entry_id}-edition select[name='meal']")
    settled(select)
    select.select_option(target)
    phone.locator(f"#entree-{entry_id}-edition").get_by_role("button", name=TEXT("action.save")).click()
    expect(phone.locator(f"#repas-{target} #entree-{entry_id}")).to_have_count(1)
    expect(phone.locator(f"#repas-{source} #entree-{entry_id}")).to_have_count(0)
    expect(phone.locator(f"#repas-{target} #entree-{entry_id} summary")).to_be_focused()
    expect(phone.locator("#annonce")).to_contain_text(LENTILS)
    assert phone.evaluate(STILL_THERE) == "same document"
    food_log.delete_entry(food_app.engine, USER, entry_id, datetime.now(UTC))


@pytest.mark.parametrize(("source", "target"), [("dinner", "lunch"), ("snack", "dinner")])
def test_a_quick_entry_moved_to_another_meal_shows_in_the_target_meal_in_place(
    phone: Page, food_app: LiveApp, source: str, target: str
) -> None:
    """N5 (and N9 logged sets, stored as quick entries): same move through the quick edit form."""
    day = date.fromisoformat(MOVE_DAY)
    quick_id = food_log.add_quick(
        food_app.engine,
        USER,
        day,
        food_log.QuickInput(source, f"Deplace {source}", {"energy": "300"}),
        datetime.now(UTC),
        today(),
    )
    phone.goto(food_app.url + f"/nutrition/{MOVE_DAY}")
    phone.wait_for_load_state("load")
    phone.evaluate(MARK)
    phone.locator(f"#rapide-{quick_id} summary").click()
    select = phone.locator(f"#rapide-{quick_id}-edition select[name='meal']")
    settled(select)
    select.select_option(target)
    phone.locator(f"#rapide-{quick_id}-edition").get_by_role("button", name=TEXT("action.save")).click()
    expect(phone.locator(f"#repas-{target} #rapide-{quick_id}")).to_have_count(1)
    expect(phone.locator(f"#repas-{source} #rapide-{quick_id}")).to_have_count(0)
    expect(phone.locator(f"#repas-{target} #rapide-{quick_id} summary")).to_be_focused()
    assert phone.evaluate(STILL_THERE) == "same document"
    food_log.delete_quick(food_app.engine, USER, quick_id, datetime.now(UTC))
