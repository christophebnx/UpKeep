"""N1 food pages in real browsers: the two lentil foods and « un bol » created through the forms,
the search « lentille », clean render at 360 / 1280 px light and dark, 48 px targets (D-120..D-123)."""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import count

import pytest
import sqlalchemy as sa
from conftest import LiveApp, pairing_code
from playwright.sync_api import Browser, Page, expect
from test_pages import Watched
from test_variables import WIDER_THAN_VIEWPORT, assert_clean, watched  # noqa: F401

from upkeep.domain.ciqual import CiqualFood
from upkeep.domain.foods import Nutrients
from upkeep.services import devices
from upkeep.storage import foods as food_queries
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
_COUNTER = count()
INLINE = """() => ({
  styles: document.querySelectorAll('style').length,
  scripts: [...document.scripts].filter((s) => !s.src).length,
  styleAttributes: document.querySelectorAll('[style]').length,
})"""
SMALL_TARGETS = """() => [...document.querySelectorAll(
    'a.button, button, summary, a.row, input[type=text], input[type=search]')]
  .filter((el) => el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height < 47.5)
  .map((el) => `${el.tagName}#${el.id} ${el.getBoundingClientRect().height}`)"""
DRY = ("Lentilles vertes, sèches", "raw", "353", {"protein": "24,6", "fibre": "17", "salt": "0,01"})
COOKED = ("Lentilles vertes, cuites", "cooked", "116", {"protein": "8,9", "fibre": "7,9"})


def check_page(watched: Watched, *, overflow: str = WIDER_THAN_VIEWPORT, inline: str = INLINE) -> None:  # noqa: F811
    """The shared page checks; `overflow` and `inline` are the scripts a page may swap (N8: its day
    table scrolls inside its wrapper, Chart.js sizes its canvas through the CSSOM)."""
    assert_clean(watched)
    assert watched.page.evaluate(overflow) == []
    assert watched.page.evaluate(inline) == {"styles": 0, "scripts": 0, "styleAttributes": 0}
    assert watched.page.evaluate(SMALL_TARGETS) == []


def create_food(page: Page, base: str, name: str, state: str, energy: str, more: dict[str, str]) -> None:
    page.goto(base + "/aliments/nouveau")
    page.locator("#aliment-nom").fill(name)
    page.locator(f"#aliment-etat-{state}").check()
    page.locator("#aliment-nutriment-energy").fill(energy)
    for key, text in more.items():
        page.locator(f"#aliment-nutriment-{key}").fill(text)
    page.get_by_role("button", name=TEXT("food.create")).click()
    expect(page.locator("#aliment-titre")).to_have_text(name)
    page.wait_for_load_state()  # htmx has processed the new page before the next click


def test_create_the_lentils_a_portion_and_search(browser: Browser, catalog_live_app: LiveApp) -> None:
    """Created once (a personal name is unique), then found by « lentille » at 360 and 1280 px."""
    token = devices.pair(
        catalog_live_app.engine, pairing_code(catalog_live_app, "foods"), datetime.now(UTC)
    ).token
    assert token is not None
    base = catalog_live_app.url
    cookie = {"name": COOKIE_NAME, "value": token, "url": base + "/", "httpOnly": True, "sameSite": "Strict"}
    for width in (360, 1280):
        context = browser.new_context(viewport={"width": width, "height": 800})
        context.add_cookies([cookie])  # type: ignore[list-item]
        page = context.new_page()
        if width == 360:
            create_food(page, base, *DRY)
            create_food(page, base, *COOKED)
            page.locator("#portion-nouvelle").fill("un bol")
            page.locator("#portion-grammes").fill("200")
            page.locator("#portion-formulaire").get_by_role("button", name=TEXT("action.add")).click()
            portions = page.locator("#aliment-portions")
            expect(portions).to_contain_text("un bol")
            expect(portions).to_contain_text("200")
            expect(portions).to_contain_text("232")
        page.goto(base + "/aliments")
        page.locator("#q").fill("lentille")
        results = page.locator("#resultats")
        expect(results.get_by_text("Lentilles vertes, sèches").first).to_be_visible()
        expect(results.get_by_text("Lentilles vertes, cuites").first).to_be_visible()
        context.close()


@pytest.mark.parametrize("path", ["/aliments", "/aliments/nouveau"])
def test_food_pages_render_clean(watched: Watched, live_server: str, path: str) -> None:  # noqa: F811
    watched.page.goto(live_server + path)
    watched.page.wait_for_load_state("load")
    check_page(watched)


def test_the_detail_page_renders_clean_and_lists_the_food(watched: Watched, live_server: str) -> None:  # noqa: F811
    page = watched.page
    name = f"Pois chiches {next(_COUNTER)} {watched.scheme} {page.viewport_size['width']}"  # type: ignore[index]
    create_food(page, live_server, name, "cooked", "139", {"fat": "2,6"})
    check_page(watched)
    page.locator("#portion-nouvelle").fill("une louche")
    page.locator("#portion-grammes").fill("120")
    page.locator("#portion-formulaire").get_by_role("button", name=TEXT("action.add")).click()
    expect(page.locator("#aliment-portions")).to_contain_text("une louche")
    check_page(watched)
    page.goto(live_server + "/aliments")
    expect(page.get_by_role("link", name=name)).to_be_visible()
    check_page(watched)


def seed_ciqual(live_app: LiveApp, name: str) -> int:
    """A CIQUAL food with unknown energy straight into the live database (the import is a CLI)."""
    code = str(500000 + next(_COUNTER))
    item = CiqualFood(code, name, Nutrients.from_mapping({"protein": 8900}))
    with live_app.engine.begin() as connection:
        food_queries.insert_ciqual(connection, 1, [item], "2026-12-16T00:00:00Z")
        return int(
            connection.execute(
                sa.select(schema.food.c.id).where(schema.food.c.ciqual_code == code)
            ).scalar_one()
        )


def test_the_ciqual_copy_flow_renders_clean(watched: Watched, live_app: LiveApp) -> None:  # noqa: F811
    """CIQUAL page, copy page (191-character name refused as too long, then shortened) and the copy's page."""
    page = watched.page
    width = page.viewport_size["width"] if page.viewport_size else 0
    long_name = f"Lentilles CIQUAL {next(_COUNTER)} {watched.scheme} {width} " + "très long " * 17
    food_id = seed_ciqual(live_app, long_name[:191])
    page.goto(f"{live_app.url}/aliments/{food_id}")
    expect(page.locator("#aliment-copier")).to_be_visible()
    assert "Etalab 2.0" in page.locator("main").inner_text()
    check_page(watched)
    page.locator("#aliment-copier").click()
    expect(page).to_have_url(f"{live_app.url}/aliments/{food_id}/copie")
    expect(page.locator("#aliment-nom")).to_be_focused()
    check_page(watched)
    page.locator("#aliment-etat-cooked").check()
    page.locator("#aliment-nutriment-energy").fill("116")
    page.get_by_role("button", name=TEXT("food.copy_action")).click()
    expect(page.locator("#aliment-formulaire")).to_contain_text(TEXT("catalog.error.too_long", max=160))
    expect(page.locator("#aliment-nom")).to_be_focused()
    check_page(watched)
    short = f"Ma copie {next(_COUNTER)} {watched.scheme} {width}"
    page.locator("#aliment-nom").fill(short)
    page.get_by_role("button", name=TEXT("food.copy_action")).click()
    expect(page.locator("#aliment-titre")).to_have_text(short)
    expect(page.locator("#aliment-origine")).to_contain_text(TEXT("food.copied_from"))
    page.wait_for_load_state()
    check_page(watched)
    page.locator("#aliment-origine a").click()
    expect(page.locator("#aliment-copier")).to_be_visible()
