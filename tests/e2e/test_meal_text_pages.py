"""A1 text meal parsing in real browsers (docs/ui-spec.md "A1 — "), with the scripted fake AI:
capture, draft with one highlighted row, resolve it by search, commit, the day view lists the
entries; clean render at 360 / 1280 px light and dark (no foreign request, no CSP error, no
overflow, no inline script or style, 48 px targets). Skipped when the engine is not installed."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from itertools import count
from zoneinfo import ZoneInfo

import pytest
from conftest import LiveApp, _served
from playwright.sync_api import Browser, expect
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm, StaticGateway
from test_food_log_pages import paired
from test_food_pages import INLINE, SMALL_TARGETS, check_page
from test_pages import SCHEMES, WIDTHS, Watched
from test_variables import WIDER_THAN_VIEWPORT, assert_clean  # noqa: F401

from upkeep.services import foods
from upkeep.services.foods import FoodForm
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
USER = 1
_RUNS = count()
SPICES = (
    ("harissa", "pimentine"),
    ("wasabi", "raifort"),
    ("curcuma", "gingembre"),
    ("paprika", "safranette"),
)  # far apart: a remembered alias must not fuzzy-match the next run


def today() -> date:
    return datetime.now(ZoneInfo("Europe/Brussels")).date()


def prepare(engine: Engine) -> None:
    now = datetime.now(UTC)
    yogurt = foods.create(engine, USER, FoodForm("Yaourt nature", "as_sold", None, {"energy": "60"}), now)
    foods.add_portion(engine, USER, yogurt, "pot", "125")


@pytest.fixture(scope="module")
def fake(browser: Browser) -> FakeLlm:
    del browser
    return FakeLlm("{}")


@pytest.fixture(scope="module")
def ai_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory, fake: FakeLlm) -> Iterator[LiveApp]:
    """A live app with a fake AI, one per module and browser engine (the flows commit entries)."""
    del browser
    yield from _served(tmp_path_factory.mktemp("mealtext"), prepare, StaticGateway(fake))


@pytest.fixture(scope="module")
def plain_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser
    yield from _served(tmp_path_factory.mktemp("noai"))


@pytest.fixture(params=[(w, s) for w in WIDTHS for s in SCHEMES], ids=lambda p: f"{p[0]}px-{p[1]}")
def watched(request: pytest.FixtureRequest, browser: Browser, ai_app: LiveApp) -> Iterator[Watched]:
    width, scheme = request.param
    context = paired(browser, ai_app, width, scheme)
    yield Watched(context.new_page(), ai_app.url, scheme)
    context.close()


def audit(watched: Watched) -> None:
    check_page(watched)
    assert watched.page.evaluate(INLINE) == {"styles": 0, "scripts": 0, "styleAttributes": 0}
    assert watched.page.evaluate(SMALL_TARGETS) == []


def test_capture_draft_resolve_by_search_and_commit(watched: Watched, ai_app: LiveApp, fake: FakeLlm) -> None:
    run = next(_RUNS)
    said, food_word = SPICES[
        run % len(SPICES)
    ]  # a remembered pick would resolve the next run's row by itself
    foods.create(
        ai_app.engine,
        USER,
        FoodForm(f"Condiment {food_word}", "as_sold", None, {"energy": "40"}),
        datetime.now(UTC),
    )
    items = [
        {"name": "yaourt", "quantity": 1, "unit": None, "parts": None},
        {"name": said, "quantity": 120, "unit": "g", "parts": None},
    ]
    fake.script(json.dumps({"items": items}))
    page = watched.page
    page.goto(ai_app.url + f"/repas-texte?date={today().isoformat()}&repas=lunch")
    page.wait_for_load_state("load")
    audit(watched)
    page.locator("#texte-saisie").fill(f"un yaourt et 120 g d'{said}")
    page.get_by_role("button", name=TEXT("meal_text.submit")).click()
    expect(page.locator("#brouillon-formulaire")).to_be_visible(timeout=15000)
    page.wait_for_load_state("load")
    expect(page.locator(".draft-row--unresolved")).to_have_count(1)
    audit(watched)
    page.locator("#ligne-1 summary").click()
    page.locator("#recherche-1").fill(f"condiment {food_word}")
    page.locator("#resultats-1 button.row__pick").first.click()
    expect(page.locator(".draft-row--unresolved")).to_have_count(0)
    audit(watched)
    page.get_by_role("button", name=TEXT("meal_text.commit")).click()
    page.wait_for_url("**/nutrition/**")
    expect(page.locator("#repas-lunch")).to_contain_text("Yaourt nature")
    expect(page.locator("#repas-lunch")).to_contain_text(f"Condiment {food_word}")
    audit(watched)


def test_the_day_view_offers_the_entry_point_and_the_ai_controls_wait_long_enough(
    watched: Watched, ai_app: LiveApp
) -> None:
    page = watched.page
    page.goto(ai_app.url + "/nutrition")
    page.wait_for_load_state("load")
    page.locator(".site-nav__group > summary", has_text=TEXT("nav.group_nutrition")).click()  # A2a group
    expect(page.locator("a[href^='/repas-texte']").first).to_be_visible()
    page.goto(ai_app.url + "/repas-texte")
    assert "timeout" in (page.locator("#texte-formulaire").get_attribute("hx-request") or "")
    audit(watched)


def test_without_an_ai_adapter_the_day_view_has_no_entry_link(browser: Browser, plain_app: LiveApp) -> None:
    context = paired(browser, plain_app, 360)
    page = context.new_page()
    page.goto(plain_app.url + "/nutrition")
    assert page.locator("a[href^='/repas-texte']").count() == 0
    assert page.goto(plain_app.url + "/repas-texte").status == 404  # type: ignore[union-attr]
    context.close()
