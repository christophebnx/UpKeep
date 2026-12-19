"""U2 header menus on protected pages through the TestClient (D-260 to D-264): four native
`<details>` menus, every link once, the current link and menu marked by path, no inline code."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.devices import pair_device
from support.fake_llm import FakeLlm
from test_web_history import lift, logged, make

from upkeep.config import Settings
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog
from upkeep.web.navigation import MENUS

FIXED_NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HREFS = [link.href for menu in MENUS for link in menu.links]

# path -> href of the one link marked current (None: nothing marked)
STATIC_PAGES: dict[str, str | None] = {
    "/": None,
    "/historique": "/historique",
    "/seances-types": "/seances-types",
    "/seances-types/nouvelle": "/seances-types",
    "/exercices": "/exercices",
    "/exercices/nouveau": "/exercices",
    "/variables": "/variables",
    "/variables/nouvelle": "/variables",
    "/nutrition": "/nutrition",
    "/aliments": "/aliments",
    "/aliments/nouveau": "/aliments",
    "/recettes": "/recettes",
    "/recettes/nouvelle": "/recettes",
    "/plans": "/plans",
    "/plans/nouveau": "/plans",
    "/exclusions": "/exclusions",
    "/progression": "/progression",
    "/objectifs": "/objectifs",
    "/objectifs/nouveau": "/objectifs",
    "/corps": "/corps",
    "/corps/mesures": "/corps",
    "/reglages": "/reglages",
}


@pytest.fixture
def ai_client(settings: Settings, migrated_engine: Engine) -> Iterator[TestClient]:
    app = create_app(settings, migrated_engine, clock=lambda: FIXED_NOW, run_scheduler=False, llm=FakeLlm())
    with TestClient(app) as test_client:
        test_client.cookies.set(COOKIE_NAME, pair_device(migrated_engine, "test", FIXED_NOW))
        yield test_client


def nav_of(html: str) -> str:
    start = html.index('<nav class="site-nav"')
    return html[start : html.index("</nav>", start)]


def check_nav(html: str, expected_href: str | None) -> None:
    nav = nav_of(html)
    menus = re.findall(r'<details class="site-nav__menu"([^>]*)>', nav)
    assert len(menus) == 4 and all(attrs == ' name="site-nav"' for attrs in menus)  # none open
    summaries = re.findall(r'<summary class="([^"]+)">([^<]+)</summary>', nav)
    assert [label for _, label in summaries] == [TEXT(m.label_key) for m in MENUS]
    assert re.findall(r'href="([^"]+)"', nav) == HREFS  # every link once, in order
    assert nav.count("aria-current") == nav.count('aria-current="page"') <= 1
    marked = [i for i, (cls, _) in enumerate(summaries) if "site-nav__summary--current" in cls]
    if expected_href is None:
        assert marked == [] and "aria-current" not in nav
        return
    assert f'<a class="site-nav__link" href="{expected_href}" aria-current="page">' in nav
    owner = next(i for i, m in enumerate(MENUS) if any(link.href == expected_href for link in m.links))
    assert marked == [owner]
    panel = re.findall(r"<details.*?</details>", nav, re.S)[owner]
    assert 'aria-current="page"' in panel  # the marked summary holds the marked link
    assert 'class="site-nav__link site-nav__link--' not in nav and "<script" not in nav
    assert " style=" not in nav and not re.search(r"\son[a-z]+=", nav)


@pytest.mark.parametrize(("path", "expected"), STATIC_PAGES.items())
def test_nav_on_protected_pages(client: TestClient, path: str, expected: str | None) -> None:
    response = client.get(path, headers=PAGE)
    assert response.status_code == 200, path
    check_nav(response.text, expected)


def test_nav_on_detail_pages(client: TestClient, migrated_engine: Engine) -> None:
    exercise = make(migrated_engine)
    closed = logged(migrated_engine, FIXED_NOW, {exercise: [lift(5, "100")]})
    opened = logged(migrated_engine, FIXED_NOW, {exercise: [lift(5, "100")]}, close=False)
    for path, expected in (
        (f"/exercices/{exercise}", "/exercices"),
        (f"/seances/{closed}", "/historique"),
        (f"/seances/{opened}", "/historique"),  # by path: an open session is under Sport / Historique
        (f"/progression/{exercise}", "/progression"),
        ("/nutrition/2026-11-03", "/nutrition"),
    ):
        response = client.get(path, headers=PAGE)
        assert response.status_code == 200, path
        check_nav(response.text, expected)


def test_nav_on_ai_pages(ai_client: TestClient) -> None:
    for path, expected in (("/repas-texte", "/nutrition"), ("/seance-texte", "/historique")):
        response = ai_client.get(path, headers=PAGE)
        assert response.status_code == 200, path
        check_nav(response.text, expected)


def test_settings_marks_settings_not_aiport(client: TestClient) -> None:
    nav = nav_of(client.get("/reglages", headers=PAGE).text)
    assert nav.count('aria-current="page"') == 1
    assert 'href="/reglages" aria-current="page"' in nav
    assert 'href="/reglages/aiport" aria-current' not in nav and 'href="/reglages/aiport">' in nav


def test_aiport_link_labels_and_menu_names(client: TestClient) -> None:
    nav = nav_of(client.get("/", headers=PAGE).text)
    for key in ("nav.settings", "nav.aiport", "nav.journal", "nav.plans", "nav.exclusions"):
        assert f">{TEXT(key)}</a>" in nav
    assert "site-nav__more" not in nav and "site-nav__list" not in nav


def test_error_and_pairing_pages_have_no_nav(unpaired_client: TestClient, client: TestClient) -> None:
    assert "site-nav" not in unpaired_client.get("/appairage", headers=PAGE).text.split("<main")[0]
    missing = client.get("/exercices/999999", headers=PAGE)
    assert missing.status_code == 404 and "site-nav__menu" not in missing.text
