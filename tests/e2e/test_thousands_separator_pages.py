"""U1 (D-200, D-201) in real browsers at 360 px: chart axis ticks and tooltips grouped with U+202F
(decimal ticks with the comma), the food-log stepper crossing 999 g shows « 1 000 », a typed or pasted
quantity is saved, and a grouped number never wraps. Skipped when the browser engine is not installed."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from itertools import count
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from conftest import LiveApp, _served, pairing_code, settled
from playwright.sync_api import Browser, Page, expect
from sqlalchemy.engine import Engine

from upkeep.services import devices, exercises, foods, sessions
from upkeep.services.exercises import ExerciseForm
from upkeep.services.foods import FoodForm
from upkeep.storage import schema
from upkeep.web.auth import COOKIE_NAME

pytestmark = pytest.mark.browser
USER = 1
NNBSP = "\u202f"
NBSP = "\u00a0"
LENTILS = "Lentilles vertes, cuites"
_DEVICES = count()
MAIN_CANVAS = "section[aria-labelledby='evolution-titre'] canvas[data-chart-src]"  # not the P1 chart
CHART = "Chart.getChart(document.querySelector('canvas[data-chart-src]'))"
TICKS = f"() => {CHART}.scales.y.ticks.map((tick) => tick.label)"
ONE_LINE = """(text) => {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    const at = node.nodeValue.indexOf(text);
    if (at < 0 || !node.parentElement.checkVisibility()) continue;
    const range = document.createRange();
    range.setStart(node, at);
    range.setEnd(node, at + text.length);
    const tops = new Set([...range.getClientRects()].map((rect) => Math.round(rect.top)));
    return tops.size;
  }
  return -1;
}"""


def today() -> date:
    return datetime.now(ZoneInfo("Europe/Brussels")).date()


def prepare(engine: Engine) -> None:
    now = datetime.now(UTC)
    foods.create(engine, USER, FoodForm(LENTILS, "cooked", None, {"energy": "116"}), now)
    for name, loads in (("Presse test", ("1000", "2500", "3500")), ("Presse fine", ("1000", "1001,5"))):
        exercise = exercises.create(engine, USER, ExerciseForm(name, "strength", "gym"))
        for index, load in enumerate(loads):
            when = now - timedelta(days=len(loads) - index)
            session_id = sessions.start(engine, USER, None, "gym", when, UTC)
            block = sessions.pick(engine, USER, session_id, None, exercise).block
            assert block is not None
            sessions.confirm_set(
                engine, USER, session_id, block.id, "work", {"reps": "5", "weight": load}, when
            )
            sessions.close(engine, USER, session_id, when + timedelta(minutes=30))


@pytest.fixture(scope="module")
def u1_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser
    yield from _served(tmp_path_factory.mktemp("u1"), prepare)


@pytest.fixture
def phone(browser: Browser, u1_app: LiveApp) -> Iterator[Page]:
    token = devices.pair(u1_app.engine, pairing_code(u1_app, f"u1-{next(_DEVICES)}"), datetime.now(UTC)).token
    assert token is not None
    context = browser.new_context(viewport={"width": 360, "height": 800})
    context.add_cookies(
        [
            {
                "name": COOKIE_NAME,
                "value": token,
                "url": u1_app.url + "/",
                "httpOnly": True,
                "sameSite": "Strict",
            }
        ]
    )
    yield context.new_page()
    context.close()


def exercise_id(app: LiveApp, name: str) -> int:
    with app.engine.connect() as connection:
        return connection.execute(
            sa.select(schema.exercise.c.id).where(schema.exercise.c.name == name)
        ).scalar_one()


def open_chart(page: Page, app: LiveApp, name: str) -> None:
    page.goto(f"{app.url}/progression/{exercise_id(app, name)}")
    expect(page.locator(MAIN_CANVAS)).to_have_attribute("data-chart-state", "ready")


def test_chart_ticks_from_1000_are_grouped(phone: Page, u1_app: LiveApp) -> None:
    open_chart(phone, u1_app, "Presse test")
    ticks = phone.evaluate(TICKS)
    assert ticks and all(re.fullmatch(r"\d{1,3}(\u202f\d{3})*", label) for label in ticks), ticks
    assert any(NNBSP in label for label in ticks), ticks
    assert not any(NBSP in label or " " in label for label in ticks), ticks


def test_decimal_chart_ticks_use_the_comma_and_group_the_integer_part(phone: Page, u1_app: LiveApp) -> None:
    open_chart(phone, u1_app, "Presse fine")
    ticks = phone.evaluate(TICKS)
    assert any("," in label for label in ticks), ticks
    assert all(re.fullmatch(r"\d\u202f\d{3}(,\d+)?", label) for label in ticks), ticks


def test_the_tooltip_text_is_grouped(phone: Page, u1_app: LiveApp) -> None:
    open_chart(phone, u1_app, "Presse test")
    texts = phone.evaluate(f"() => {CHART}.data.datasets.flatMap((set) => set.texts || [])")
    data = phone.evaluate(
        "(src) => fetch(src).then((r) => r.json())",
        phone.locator(MAIN_CANVAS).get_attribute("data-chart-src"),
    )
    assert data["group"] == NNBSP and data["decimal"] == ","
    shown = [text for series in data["series"] for text in series["texts"]]
    assert any(NNBSP in text for text in shown), (shown, texts)


def open_quantity_form(page: Page, app: LiveApp) -> None:
    page.goto(app.url + "/nutrition")
    page.wait_for_load_state("load")
    page.locator("#ajouter-dinner").click()
    settled(page.locator("#recherche-dinner"))
    page.locator("#recherche-dinner").fill("lentille")
    name = page.get_by_role("button", name=LENTILS).first
    settled(name)
    name.click()
    settled(page.locator("#saisie-dinner-grammes"))


def test_the_stepper_crosses_999_and_shows_1_000(phone: Page, u1_app: LiveApp) -> None:
    open_quantity_form(phone, u1_app)
    grams = phone.locator("#saisie-dinner-grammes")
    grams.fill("995")
    phone.locator("#saisie-dinner-grammes-plus").click()
    expect(grams).to_have_value(f"1{NNBSP}000")
    settled(grams)
    phone.locator("#saisie-dinner-formulaire").get_by_role("button", name="Ajouter").click()
    expect(phone.locator("#repas-dinner")).to_contain_text(f"1{NNBSP}000{NBSP}g")
    with u1_app.engine.connect() as connection:
        stored = connection.execute(sa.select(schema.food_entry.c.grams)).scalars().all()
    assert 1000 in stored


@pytest.mark.parametrize(
    "typed", ["1250", f"1{NNBSP}250", f"1{NBSP}250", "1 250"], ids=["plain", "nnbsp", "nbsp", "space"]
)
def test_a_typed_quantity_is_saved_and_shown_grouped_on_one_line(
    phone: Page, u1_app: LiveApp, typed: str
) -> None:
    open_quantity_form(phone, u1_app)
    phone.locator("#saisie-dinner-grammes").fill(typed)
    phone.locator("#saisie-dinner-formulaire").get_by_role("button", name="Ajouter").click()
    shown = f"1{NNBSP}250"
    expect(phone.locator("#repas-dinner")).to_contain_text(f"{shown}{NBSP}g")
    assert phone.evaluate(ONE_LINE, shown) == 1  # the number never wraps
    assert phone.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0
    with u1_app.engine.connect() as connection:
        stored = connection.execute(sa.select(schema.food_entry.c.grams)).scalars().all()
    assert 1250 in stored


def closed_session_url(app: LiveApp) -> str:
    with app.engine.connect() as connection:
        session_id = connection.execute(sa.select(sa.func.max(schema.session.c.id))).scalar_one()
    return f"{app.url}/seances/{session_id}"


@pytest.mark.parametrize(
    ("width", "scheme"), [(360, "light"), (1280, "dark")], ids=["phone-light", "desktop-dark"]
)
def test_measured_kcal_5_000_is_accepted_and_a_bad_grouping_is_linked_to_its_error(
    browser: Browser, u1_app: LiveApp, width: int, scheme: str
) -> None:
    token = devices.pair(
        u1_app.engine, pairing_code(u1_app, f"u1-kcal-{next(_DEVICES)}"), datetime.now(UTC)
    ).token
    assert token is not None
    context = browser.new_context(viewport={"width": width, "height": 800}, color_scheme=scheme)  # type: ignore[arg-type]
    context.add_cookies(
        [
            {
                "name": COOKIE_NAME,
                "value": token,
                "url": u1_app.url + "/",
                "httpOnly": True,
                "sameSite": "Strict",
            }
        ]
    )
    page = context.new_page()
    page.goto(closed_session_url(u1_app))
    page.locator("#seance-energie summary").first.click()
    field = page.locator("#energie-kcal")
    field.fill("12 34")
    page.get_by_role("button", name="Enregistrer").click()
    expect(field).to_have_attribute("aria-invalid", "true")
    described = field.get_attribute("aria-describedby")
    assert described and "energie-kcal-erreur" in described.split()
    assert page.locator("#energie-kcal-erreur").inner_text().strip()
    field.fill("5 000")
    page.get_by_role("button", name="Enregistrer").click()
    page.locator("#seance-energie summary").first.click()
    expect(page.locator("#energie-kcal")).to_have_value(f"5{NNBSP}000")
    assert page.locator("#energie-kcal").get_attribute("pattern") is None
    assert page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0
    context.close()
