"""The header menus and the current link of a path (D-260)."""

from __future__ import annotations

import pytest

from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog
from upkeep.web.navigation import MENUS, Current, current


@pytest.mark.parametrize(
    ("path", "menu", "link"),
    [
        ("/historique", "sport", "history"),
        ("/seances/7", "sport", "history"),
        ("/seance-texte", "sport", "history"),
        ("/seance-texte/3", "sport", "history"),
        ("/seance-passee", "sport", "history"),
        ("/seances-types", "sport", "templates"),
        ("/seances-types/2", "sport", "templates"),
        ("/exercices", "sport", "exercises"),
        ("/exercices/12", "sport", "exercises"),
        ("/variables/nouvelle", "sport", "variables"),
        ("/nutrition", "nutrition", "journal"),
        ("/nutrition/2026-11-03", "nutrition", "journal"),
        ("/nutrition/semaine", "nutrition", "journal"),
        ("/nutrition/mois/2026-12", "nutrition", "journal"),
        ("/repas-texte/4", "nutrition", "journal"),
        ("/aliments", "nutrition", "foods"),
        ("/recettes/5", "nutrition", "recipes"),
        ("/plats", "nutrition", "sets"),
        ("/plats/3", "nutrition", "sets"),
        ("/plans/3", "nutrition", "plans"),
        ("/exclusions", "nutrition", "exclusions"),
        ("/progression", "progress", "progress"),
        ("/progression/9", "progress", "progress"),
        ("/rm/5", "progress", "progress"),
        ("/objectifs/1", "progress", "goals"),
        ("/corps", "progress", "body"),
        ("/corps/mesures", "progress", "body"),
        ("/reglages", "config", "settings"),
        ("/reglages/profil", "config", "settings"),
        ("/reglages/aiport", "config", "aiport"),
        ("/reglages/aiport/test", "config", "aiport"),
    ],
)
def test_current_of_a_path(path: str, menu: str, link: str) -> None:
    assert current(path) == Current(menu, link)


def test_a_longer_prefix_is_not_shadowed_by_a_shorter_one() -> None:
    assert current("/seances-types/2") == Current("sport", "templates")
    assert current("/reglages") == Current("config", "settings")
    assert current("/reglages/aiport") == Current("config", "aiport")


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "",
        "/nutritionx",
        "/seancesx",
        "/api/export",
        "/appairage",
        "/reglagesx",
        "/Historique",
        "historique",
    ],
)
def test_unknown_paths_mark_nothing(path: str) -> None:
    assert current(path) is None


def test_trailing_slash_still_matches() -> None:
    assert current("/historique/") == Current("sport", "history")


def test_menus_order_labels_and_links() -> None:
    assert [m.key for m in MENUS] == ["sport", "nutrition", "progress", "config"]
    assert [m.label_key for m in MENUS] == [
        "nav.menu.sport", "nav.menu.nutrition", "nav.menu.progress", "nav.menu.config",
    ]  # fmt: skip
    assert [len(m.links) for m in MENUS] == [4, 6, 4, 2]
    assert [link.href for m in MENUS for link in m.links][-2:] == ["/reglages", "/reglages/aiport"]


def test_hrefs_and_keys_are_unique_and_labels_exist() -> None:
    links = [link for m in MENUS for link in m.links]
    assert len({link.href for link in links}) == len(links) == 16
    assert len({link.key for link in links}) == len(links)
    text = load_catalog(CATALOG).text
    for key in [m.label_key for m in MENUS] + [link.label_key for link in links]:
        assert text(key) != key, key
    assert [text(m.label_key) for m in MENUS] == ["Sport", "Nutrition", "Progression", "Config"]


def test_every_link_is_current_on_its_own_href() -> None:
    for menu in MENUS:
        for link in menu.links:
            assert current(link.href) == Current(menu.key, link.key)


@pytest.mark.parametrize(
    "path", ["/macros", "/macros/2026-12-19", "/macros/semaine", "/macros/semaine/2026-12-14"]
)
def test_macros_pages_mark_progress_macros(path: str) -> None:
    assert current(path) == Current("progress", "macros")


def test_the_macros_chart_api_marks_no_menu() -> None:
    assert current("/api/macros/jour/2026-12-19") is None
