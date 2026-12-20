"""Header menus and the current link of a path (D-260): pure data and one pure function."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Link:
    """One header link: its key, target, label key and the path prefixes that mark it current."""

    key: str
    href: str
    label_key: str
    prefixes: tuple[str, ...]


@dataclass(frozen=True)
class Menu:
    """One header dropdown menu."""

    key: str
    label_key: str
    links: tuple[Link, ...]


@dataclass(frozen=True)
class Current:
    """Keys of the menu and the link that hold the current page."""

    menu: str
    link: str


def _link(key: str, href: str, label_key: str, *extra: str) -> Link:
    return Link(key, href, label_key, (href, *extra))


MENUS: tuple[Menu, ...] = (
    Menu(
        "sport",
        "nav.menu.sport",
        (
            _link("history", "/historique", "nav.history", "/seances", "/seance-texte", "/seance-passee"),
            _link("templates", "/seances-types", "nav.templates"),
            _link("exercises", "/exercices", "nav.exercises"),
            _link("variables", "/variables", "nav.variables"),
        ),
    ),
    Menu(
        "nutrition",
        "nav.menu.nutrition",
        (
            _link("journal", "/nutrition", "nav.journal", "/repas-texte"),
            _link("foods", "/aliments", "nav.foods"),
            _link("recipes", "/recettes", "nav.recipes"),
            _link("sets", "/plats", "nav.macro_sets"),
            _link("plans", "/plans", "nav.plans"),
            _link("exclusions", "/exclusions", "nav.exclusions"),
        ),
    ),
    Menu(
        "progress",
        "nav.menu.progress",
        (
            _link("progress", "/progression", "nav.progress", "/rm"),
            _link("goals", "/objectifs", "nav.goals"),
            _link("body", "/corps", "nav.body"),
            _link("macros", "/macros", "nav.macros"),
        ),
    ),
    Menu(
        "config",
        "nav.menu.config",
        (
            _link("settings", "/reglages", "nav.settings"),
            _link("aiport", "/reglages/aiport", "nav.aiport"),
        ),
    ),
)


def _matches(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def current(path: str) -> Current | None:
    """The menu and link holding `path` (longest matching prefix wins), or None."""
    best: tuple[int, Current] | None = None
    for menu in MENUS:
        for link in menu.links:
            for prefix in link.prefixes:
                if _matches(path, prefix) and (best is None or len(prefix) > best[0]):
                    best = (len(prefix), Current(menu.key, link.key))
    return best[1] if best else None
