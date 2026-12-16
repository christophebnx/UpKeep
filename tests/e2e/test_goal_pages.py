"""C1 pages in real browsers (docs/ui-spec.md "C1 — Objectifs list", "C1 — Goal form", "C1 —
Settings: Profil"): clean render at 360 / 1280 px, the two-tap goal creation, the pace form, the
delete flow focus. Skipped when the browser engine is not installed."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect
from test_pages import Watched
from test_variables import WIDER_THAN_VIEWPORT, assert_clean, watched  # noqa: F401

from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
PATHS = (
    "/objectifs",
    "/objectifs/nouveau",
    "/objectifs/nouveau?metrique=body.weight",
    "/objectifs/nouveau?metrique=performance.best_pace",
    "/reglages",
)


@pytest.mark.parametrize("path", PATHS)
def test_pages_render_clean(watched: Watched, live_server: str, path: str) -> None:  # noqa: F811
    watched.page.goto(live_server + path)
    watched.page.wait_for_load_state("load")
    assert_clean(watched)
    assert watched.page.evaluate(WIDER_THAN_VIEWPORT) == []


def test_create_a_weight_goal_in_two_taps_and_delete_it(watched: Watched, live_server: str) -> None:  # noqa: F811
    page: Page = watched.page
    page.goto(live_server + "/objectifs/nouveau")
    page.get_by_role("link", name=TEXT("metric.body.weight")).click()
    page.locator("#objectif-cible").fill("85")
    page.get_by_role("button", name=TEXT("goal.create")).click()
    page.wait_for_url("**/objectifs")
    row = page.locator("a.row--goal", has_text="85")
    expect(row.first).to_be_visible()
    row.first.click()
    page.locator("#objectif-supprimer").click()
    expect(page.locator("#objectif-suppression-annuler")).to_be_focused()
    page.locator("#objectif-supprimer-confirmer").click()
    page.wait_for_url("**/objectifs?supprime=1")
    expect(page.get_by_text(TEXT("goals.deleted_notice"))).to_be_visible()
