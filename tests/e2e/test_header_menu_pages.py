"""U2 header menus in real browsers: two taps to every listed page from any protected page, the
current section marked, keyboard use (docs/architecture/2026-12-19-u2-grouped-navigation.md)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from conftest import LiveApp
from playwright.sync_api import Browser, Locator, Page, expect

from upkeep.services import exercises, sessions
from upkeep.services.exercises import ExerciseForm
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog
from upkeep.web.navigation import MENUS

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
USER = 1
CURRENT = re.compile(r"site-nav__summary--current")
# the 13 pages built in U2 (the aiport page belongs to A2)
TARGETS = [(m, link) for m in MENUS for link in m.links if link.href != "/reglages/aiport"]


@pytest.fixture
def phone(browser: Browser, live_app: LiveApp, device_cookies: list[dict[str, object]]) -> Iterator[Page]:
    context = browser.new_context(viewport={"width": 360, "height": 800})
    context.add_cookies(device_cookies)  # type: ignore[arg-type]
    page = context.new_page()
    yield page
    context.close()


@pytest.fixture
def desktop(browser: Browser, live_app: LiveApp, device_cookies: list[dict[str, object]]) -> Iterator[Page]:
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    context.add_cookies(device_cookies)  # type: ignore[arg-type]
    page = context.new_page()
    yield page
    context.close()


def open_session(live_app: LiveApp) -> int:
    name = f"Nav squat {datetime.now(UTC).timestamp()}"
    exercises.create(live_app.engine, USER, ExerciseForm(name, "strength", "gym"))
    return sessions.start(live_app.engine, USER, None, "gym", datetime.now(UTC), UTC)


def summary_of(page: Page, menu_key: str) -> Locator:
    index = [m.key for m in MENUS].index(menu_key)
    return page.locator(".site-nav__summary").nth(index)


@pytest.mark.parametrize("start", ["home", "session", "settings"])
def test_every_menu_link_in_two_taps(phone: Page, live_app: LiveApp, start: str) -> None:
    paths = {"home": "/", "session": f"/seances/{open_session(live_app)}", "settings": "/reglages"}
    for menu, link in TARGETS:
        phone.goto(live_app.url + paths[start])
        summary_of(phone, menu.key).click()  # tap 1
        target = phone.locator(f'.site-nav__menu[open] .site-nav__link[href="{link.href}"]')
        expect(target).to_be_visible()
        with phone.expect_navigation():
            target.click()  # tap 2
        assert phone.url.endswith(link.href) or link.href in phone.url, (menu.key, link.href, phone.url)
        expect(phone.locator('.site-nav__link[aria-current="page"]')).to_have_attribute("href", link.href)
        expect(phone.locator(".site-nav__summary--current")).to_have_count(1)
        expect(summary_of(phone, menu.key)).to_have_class(CURRENT)
        expect(phone.locator(".site-nav__menu[open]")).to_have_count(0)  # a new page loads closed


def test_aiport_link_is_one_tap_away(phone: Page, live_app: LiveApp) -> None:
    phone.goto(live_app.url + "/")
    summary_of(phone, "config").click()
    link = phone.locator('.site-nav__menu[open] .site-nav__link[href="/reglages/aiport"]')
    expect(link).to_be_visible()
    expect(link).to_have_text(TEXT("nav.aiport"))


def test_home_marks_no_menu(phone: Page, live_app: LiveApp) -> None:
    phone.goto(live_app.url + "/")
    expect(phone.locator(".site-nav__summary--current")).to_have_count(0)
    expect(phone.locator('.site-nav__link[aria-current="page"]')).to_have_count(0)


def test_keyboard_opens_a_menu_and_follows_a_link(desktop: Page, live_app: LiveApp) -> None:
    desktop.goto(live_app.url + "/")
    summaries = desktop.locator(".site-nav__summary")
    summaries.first.focus()
    for index in range(1, 4):  # Tab walks the four summaries in order while all are closed
        desktop.keyboard.press("Tab")
        expect(summaries.nth(index)).to_be_focused()
    summaries.first.focus()
    desktop.keyboard.press("Enter")
    expect(desktop.locator(".site-nav__menu[open]")).to_have_count(1)
    desktop.keyboard.press("Tab")
    expect(desktop.locator('.site-nav__link[href="/historique"]')).to_be_focused()
    with desktop.expect_navigation():
        desktop.keyboard.press("Enter")
    assert desktop.url.endswith("/historique")
    expect(desktop.locator('.site-nav__link[aria-current="page"]')).to_have_attribute("href", "/historique")


def test_opening_a_second_menu_closes_the_first_where_supported(desktop: Page, live_app: LiveApp) -> None:
    desktop.goto(live_app.url + "/")
    supported = desktop.evaluate("() => 'name' in HTMLDetailsElement.prototype")
    if not supported:
        pytest.skip("details name attribute not supported by this engine")
    summary_of(desktop, "sport").click()
    summary_of(desktop, "nutrition").click()
    expect(desktop.locator(".site-nav__menu[open]")).to_have_count(1)
    expect(desktop.locator(".site-nav__menu").nth(1)).to_have_attribute("open", "")
