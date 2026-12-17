"""B1 pages in real browsers (docs/ui-spec.md "B1 — Body"): clean render at 360 / 1280 px, light and
dark, the header on one line at 360 px, the quick weight log in 1, 2 and 3 taps without keyboard,
the `<details>` opening on a refusal inside it, the delete confirmation focus, a flagged coherence
and the drawn chart. Skipped when the browser engine is not installed."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import LiveApp
from playwright.sync_api import Page, expect
from test_pages import Watched
from test_variables import WIDER_THAN_VIEWPORT, assert_clean, watched  # noqa: F401

from upkeep.services import body, goals
from upkeep.services.body import MeasurementForm
from upkeep.services.goals import GoalForm
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
PATHS = (
    "/corps",
    "/corps/mesures",
    "/corps/mesures/nouvelle",
    "/corps/mesures/nouvelle?metrique=body.body_fat",
)


def _today() -> date:
    return datetime.now(ZoneInfo("Europe/Brussels")).date()


def _day(offset: int) -> str:
    return (_today() - timedelta(days=offset)).isoformat()


@pytest.mark.parametrize("path", PATHS)
def test_empty_pages_render_clean(watched: Watched, live_server: str, path: str) -> None:  # noqa: F811
    watched.page.goto(live_server + path)
    watched.page.wait_for_load_state("load")
    assert_clean(watched)
    assert watched.page.evaluate(WIDER_THAN_VIEWPORT) == []


@pytest.fixture(scope="module")
def seeded(live_app: LiveApp) -> LiveApp:
    """A week of weights (last 99,4 kg), one body fat and two goals that cannot both hold."""
    now = datetime.now(UTC)
    for offset in range(7, 0, -1):
        value = f"{99 + offset * 0.1:.1f}".replace(".", ",") if offset > 1 else "99,4"
        body.create(live_app.engine, 1, "body.weight", MeasurementForm(value, _day(offset)), _day(0), now)
    body.create(live_app.engine, 1, "body.body_fat", MeasurementForm("31", _day(1)), _day(0), now)
    goals.create(live_app.engine, 1, "body.weight", GoalForm(target="85", deadline=_day(-90)), _day(0), now)
    goals.create(live_app.engine, 1, "body.body_fat", GoalForm(target="12"), _day(0), now)
    return live_app


def test_full_page_is_clean_flagged_and_drawn(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page: Page = watched.page
    page.goto(seeded.url + "/corps")
    page.wait_for_load_state("load")
    expect(page.locator("canvas[data-chart-src]")).to_have_attribute(
        "data-chart-src", "/api/corps/graphique?metrique=body.weight"
    )
    expect(page.locator("[data-chart-state='ready']")).to_have_count(1)
    expect(page.get_by_text(TEXT("body.coherence.tag.flag"))).to_be_visible()
    assert_clean(watched)
    assert page.evaluate(WIDER_THAN_VIEWPORT) == []
    for path in ("/corps/mesures", "/corps/mesures/nouvelle?metrique=body.weight"):
        page.goto(seeded.url + path)
        assert_clean(watched)


def test_header_tracking_list_fits_and_targets_are_large(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page = watched.page
    page.goto(seeded.url + "/corps")
    tops = page.evaluate(
        "() => [...document.querySelectorAll('.site-nav__list--tracking a')]"
        ".map((a) => Math.round(a.getBoundingClientRect().top))"
    )
    # N3 header (docs/ui-spec.md "N3 — Header"): five links; 360 px = three then two, 1280 px = one line
    width = page.viewport_size["width"] if page.viewport_size else 0
    if width < 640:
        assert len(tops) == 5 and len(set(tops[:3])) == 1 and len(set(tops[3:])) == 1, tops
        assert tops[3] > tops[0], tops
    else:
        assert len(set(tops)) == 1, tops
    heights = page.evaluate(
        "() => [...document.querySelectorAll('.site-nav__list--tracking a')]"
        ".map((a) => a.getBoundingClientRect().height)"
    )
    assert min(heights) >= 48, heights
    for selector in ("#corps-poids-moins", "#corps-poids-plus", "#corps-enregistrer"):
        box = page.locator(selector).bounding_box()
        assert box is not None and box["height"] >= 48


def _minus(text: str, steps: int) -> str:
    tenths = round(float(text.replace(",", ".")) * 10) - steps
    whole, rest = divmod(tenths, 10)
    return f"{whole},{rest}" if rest else str(whole)


def test_quick_log_taps(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page = watched.page
    page.goto(seeded.url + "/corps")
    start = page.locator("#corps-poids").input_value()
    page.locator("#corps-poids-moins").click()
    expect(page.locator("#corps-poids")).to_have_value(_minus(start, 1))
    page.locator("#corps-poids-moins").click()
    expect(page.locator("#corps-poids")).to_have_value(_minus(start, 2))
    page.locator("#corps-enregistrer").click()
    page.wait_for_url("**/corps?enregistree=body.weight")
    expect(page.locator("p.form-status[role='status']")).to_contain_text(
        TEXT("metric.body.weight")
    )  # the day's mean when several
    expect(page.locator("#corps-poids")).to_have_value(_minus(start, 2))


def test_refusal_create_and_delete_focus(watched: Watched, seeded: LiveApp) -> None:  # noqa: F811
    page = watched.page
    page.goto(seeded.url + "/corps/mesures/nouvelle?metrique=body.body_fat")
    expect(page.locator("#mesure-precisions")).not_to_have_attribute("open", "")
    page.locator("#mesure-valeur").fill("abc")
    page.get_by_role("button", name=TEXT("measurement.create")).click()
    expect(page.locator("#mesure-valeur-erreur")).to_be_visible()
    expect(page.locator("#mesure-valeur")).to_be_focused()
    page.locator("#mesure-valeur").fill("30")
    page.locator("#mesure-precisions summary").click()
    page.locator("#mesure-note").fill("balance du club")
    page.get_by_role("button", name=TEXT("measurement.create")).click()
    page.wait_for_url("**/corps?enregistree=body.body_fat")
    page.goto(seeded.url + "/corps/mesures")
    page.locator("a.row--measurement").first.click()
    page.locator("#mesure-supprimer").click()
    expect(page.locator("#mesure-suppression-annuler")).to_be_focused()
