"""Saved macro set rules (N9, D-350 to D-353): a named set of the nutrients of one whole item
(« Pizza 4 fromages »), logged again with a count as a quick entry. Refusals are
`catalog.CatalogError` (codes map to `catalog.error.*` strings in `web/`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from upkeep.domain import food_log, foods
from upkeep.domain.catalog import (
    CatalogError,
    Problem,
    choice_input,
    name_taken,
    raise_if,
    text_input,
)
from upkeep.domain.foods import Nutrients
from upkeep.domain.vocabulary import MEALS

NAME_MAX = food_log.QUICK_LABEL_MAX
"""A set's name always fits a quick entry label."""
COUNT_ONE = foods.COUNT_START
"""A count of 1, in hundredths."""


@dataclass(frozen=True)
class MacroSetDraft:
    """A validated saved set: the nutrients of one item (kcal, mg), `None` unknown."""

    name: str
    nutrients: Nutrients


@dataclass(frozen=True)
class SetLog:
    """A validated logging of a set: the scaled nutrients and the count in hundredths."""

    meal: str
    label: str
    nutrients: Nutrients
    count: int


def macro_set_draft(raw_name: str | None, raw_nutrients: Mapping[str, str | None]) -> MacroSetDraft:
    """Validate a set form: a name of 1 to `NAME_MAX` characters and the nutrients of one item
    through `food_log.whole_nutrients`, every problem at once."""
    problems: list[Problem] = []
    name = text_input(problems, "name", raw_name, NAME_MAX, required=True)
    nutrients = food_log.whole_nutrients(problems, raw_nutrients)
    raise_if(problems)
    assert name is not None
    return MacroSetDraft(name, nutrients)


def check_set_name(name: str, live_names: Iterable[str], *, field: str = "name") -> None:
    """Refuse a name taken by a live set after `normalise` (D-352): archived sets do not count."""
    if name_taken(name, live_names):
        raise CatalogError([Problem(field, "macro_set_name_taken")])


def check_live(archived: bool) -> None:
    """Refuse a set that is archived (`macro_set_archived`, field `macro_set`)."""
    if archived:
        raise CatalogError([Problem("macro_set", "macro_set_archived")])


def scaled(nutrients: Nutrients, count: int) -> Nutrients:
    """The nutrients of `count` hundredths of the set: each known value rounded half up once
    (the one set-times-count rule); an unknown value stays unknown."""
    return Nutrients(tuple(None if v is None else foods.counted(v, count) for v in nutrients.values))


def _too_large(nutrients: Nutrients) -> bool:
    return any(
        value is not None and not foods.within(food_log.QUICK_LIMITS, key, value)
        for key, value in nutrients.items()
    )


def _count(problems: list[Problem], raw_count: str | None) -> int | None:
    """The count through `foods.count_input`; its range message says « portions », so a dish
    gets its own code (same params)."""
    found: list[Problem] = []
    count = foods.count_input(found, raw_count)
    problems.extend(
        Problem(p.field, "macro_set_count_range", p.params) if p.code == "portion_count_range" else p
        for p in found
    )
    return count


def set_log(
    raw_meal: str | None,
    raw_count: str | None,
    *,
    name: str,
    nutrients: Nutrients,
    local_date: date,
    today: date,
) -> SetLog:
    """Validate the logging of a set (D-352): meal, count, a scaled energy above zero and within
    the quick entry ranges, a day not after `today`; every problem at once."""
    problems: list[Problem] = []
    meal = choice_input(problems, "meal", raw_meal, MEALS)
    count = _count(problems, raw_count)
    result = nutrients
    if count is not None:
        result = scaled(nutrients, count)
        if result.of("energy") == 0:
            problems.append(Problem("count", "must_be_positive"))
        elif _too_large(result):
            problems.append(
                Problem("count", "macro_set_total_too_large", {"max": food_log.QUICK_ENERGY_MAX_KCAL})
            )
    if local_date > today:
        problems.append(Problem("date", "date_in_future"))
    raise_if(problems)
    assert meal is not None and count is not None
    return SetLog(meal, name, result, count)
