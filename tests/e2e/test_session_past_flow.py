"""L7 in real browsers (roadmap L7, docs/ui-spec.md "L7 — Past session"): from home, log a session
for yesterday 18:00-19:15 at 360 px, add a set, finish; the summary shows the typed day and times
(WebKit and Chromium; an engine not installed is skipped)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import LiveApp, pairing_code
from playwright.sync_api import Browser, Page, expect

from upkeep.services import devices
from upkeep.web.app import CATALOG
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser

TEXT = load_catalog(CATALOG).text
PHONE = {"width": 360, "height": 640}


@pytest.fixture
def phone(browser: Browser, catalog_live_app: LiveApp) -> Iterator[Page]:
    """A paired 360 x 640 page on the catalog app."""
    token = devices.pair(
        catalog_live_app.engine,
        pairing_code(catalog_live_app, f"past-{id(browser)}-{datetime.now(UTC).timestamp()}"),
        datetime.now(UTC),
    ).token
    context = browser.new_context(viewport=PHONE, color_scheme="light")
    context.add_cookies(
        [
            {
                "name": COOKIE_NAME,
                "value": token or "",
                "url": catalog_live_app.url + "/",
                "httpOnly": True,
                "sameSite": "Strict",
            }
        ]
    )
    page = context.new_page()
    page.goto(catalog_live_app.url + "/")
    yield page
    context.close()


def test_log_a_session_for_yesterday_from_home(phone: Page) -> None:
    page = phone
    yesterday = datetime.now(ZoneInfo("Europe/Brussels")).date() - timedelta(days=1)
    page.get_by_role("link", name=TEXT("home.past_session")).click()
    page.wait_for_url("**/seance-passee")
    expect(page.locator("#passee-date")).to_have_value(yesterday.isoformat())
    page.locator("#passee-debut").fill("18:00")
    page.locator("#passee-fin").fill("19:15")
    page.get_by_role("button", name="Salle A").click()
    page.wait_for_url("**/seances/*saisie=1*")
    expect(page.locator(".session .tag", has_text=TEXT("session.past_tag"))).to_be_visible()
    expect(page.get_by_text("18:00\u201319:15")).to_be_visible()

    page.locator('form.set-form input[name="reps"]').fill("8")
    page.locator('form.set-form input[name="weight"]').fill("60")
    page.locator("button.button--confirm").click()
    expect(page.locator('li[aria-current="step"] .set-row')).to_have_count(1)

    page.get_by_role("button", name=TEXT("session.close_past")).click()
    expect(page.get_by_text(TEXT("session.close_past_note"))).to_be_visible()
    page.locator("#terminer-confirmer").click()
    page.wait_for_url(lambda url: "saisie" not in url and "/seances/" in url)
    summary = TEXT(
        "session.summary_when",
        date=TEXT(
            "date.numeric",
            day=f"{yesterday.day:02d}",
            month=f"{yesterday.month:02d}",
            year=str(yesterday.year),
        ),
        start="18:00",
        end="19:15",
        duration="1\xa0h\xa015",
    )
    expect(page.get_by_text(summary)).to_be_visible()
    expect(page.get_by_role("link", name=TEXT("session.add_sets"))).to_be_visible()
    # a live session was never opened by this flow
    page.goto(page.url.split("/seances/")[0] + "/")
    expect(page.get_by_text(TEXT("home.resume"))).to_have_count(0)
