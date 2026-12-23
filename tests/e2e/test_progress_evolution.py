"""P1 in real browsers: the evolution chart and its switch at 360 and 1280 px, light and dark,
under the CSP (WebKit and Chromium; an engine not installed is skipped)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from conftest import LiveApp, _served
from playwright.sync_api import Browser, expect
from support.history import build
from test_tracking import DESKTOP, PHONE, TARGET_MIN, TEXT, watched_page

pytestmark = pytest.mark.browser

IDS: dict[str, int] = {}


@pytest.fixture(scope="module")
def evolution_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser

    def prepare(engine: object) -> None:
        IDS["squat"] = build(engine, weeks=8).exercise_ids[0]  # type: ignore[arg-type]

    yield from _served(tmp_path_factory.mktemp("evolution"), prepare)


@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["phone", "desktop"])
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_switching_series(
    browser: Browser, evolution_app: LiveApp, viewport: dict[str, int], scheme: str
) -> None:
    for watched in watched_page(browser, evolution_app, viewport, scheme):
        page = watched.page
        watched.goto(f"/progression/{IDS['squat']}")
        canvases = page.locator("canvas[data-chart-src]")
        expect(canvases).to_have_count(2)
        for index in range(2):
            expect(canvases.nth(index)).to_have_attribute("data-chart-state", "ready")
        switch = page.locator("#evolution-seances .chart-switch")
        for chip in switch.locator("a").all():
            box = chip.bounding_box()
            assert box is not None and box["height"] >= TARGET_MIN and box["width"] >= TARGET_MIN
        watched.check_clean()
        name = TEXT("progress.evolution.series.top_load")
        switch.get_by_role("link", name=name).click()
        expect(switch.get_by_role("link", name=name)).to_have_attribute("aria-current", "true")
        assert page.url.endswith("?serie=top_load#evolution-seances")
        expect(canvases.nth(1)).to_have_attribute("data-chart-state", "ready")
        watched.check_clean()
        section = page.locator("#evolution-seances")
        section.get_by_text(TEXT("progress.data_toggle")).click()
        expect(section.locator(".data-table tbody tr").first).to_be_visible()
        expect(section.locator(".data-table thead th").nth(1)).to_have_text(name)
        widths = section.locator(".data-table__scroll").evaluate("(e) => [e.scrollWidth, e.clientWidth]")
        assert widths[0] <= widths[1], f"the data table scrolls ({widths})"
        watched.check_clean()
