"""Rules of the L5 forms (D-067, D-069): the measured RM entry, the formula setting and the month
grouping of the history. Refusals are `catalog.CatalogError` problems, like every form (D-050)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from upkeep.domain import units
from upkeep.domain.catalog import CatalogError, Problem, choice_input, date_input, raise_if, unit_input
from upkeep.domain.indicators import MAX_ESTIMATION_REPS, RM_FORMULAS, STRENGTH
from upkeep.domain.text import is_digits
from upkeep.domain.timestamps import month_text

RM_NOT_STRENGTH = "rm_not_strength"


@dataclass(frozen=True)
class RmDraft:
    """A valid measured RM: n (1 to 12), the load in grams and the local date of the test."""

    n: int
    weight_g: int
    measured_on: str


def _reps(problems: list[Problem], raw: str | None) -> int | None:
    text = (raw or "").strip()
    if not text:
        problems.append(Problem("n", "required"))
        return None
    if not is_digits(text) or not 1 <= int(text) <= MAX_ESTIMATION_REPS:
        problems.append(Problem("n", "rm_reps_range"))
        return None
    return int(text)


def _weight(problems: list[Problem], raw: str | None) -> int | None:
    value = unit_input(problems, "weight", units.WEIGHT, raw, required=True)
    if value is not None and value <= 0:
        problems.append(Problem("weight", "must_be_positive"))
        return None
    return value


def rm_draft(raw_n: str | None, raw_weight: str | None, raw_date: str | None, today: str) -> RmDraft:
    """The measured RM typed in the RM form (D-069): n 1 to 12 (`rm_reps_range`), a load in kg
    (unit codes, `must_be_positive`), an ISO date (`bad_date`) not after `today`
    (`date_in_future`); every problem at once (`CatalogError`)."""
    problems: list[Problem] = []
    n = _reps(problems, raw_n)
    weight = _weight(problems, raw_weight)
    measured_on = date_input(problems, "date", raw_date, today)
    raise_if(problems)
    assert n is not None and weight is not None and measured_on is not None
    return RmDraft(n, weight, measured_on)


def check_rm_exercise(category: str) -> None:
    """Only strength exercises have RMs (`rm_not_strength`)."""
    if category != STRENGTH:
        raise CatalogError([Problem("n", RM_NOT_STRENGTH)])


def formula_draft(raw: str | None) -> str:
    """The chosen 1RM formula, one of `indicators.RM_FORMULAS` (else `invalid_choice`)."""
    problems: list[Problem] = []
    formula = choice_input(problems, "rm_formula", raw, RM_FORMULAS)
    raise_if(problems)
    assert formula is not None
    return formula


def month_key(local_date: str) -> str:
    """The month of a local ISO date, `YYYY-MM` (history grouping), through `timestamps.month_text`."""
    return month_text(date.fromisoformat(local_date))


@dataclass(frozen=True)
class MonthGroup[T]:
    """The entries of one month (`YYYY-MM`), in the order given (newest first for the lists)."""

    key: str
    items: tuple[T, ...]


def group_by_month[T](items: Iterable[T], local_date_of: Callable[[T], str]) -> tuple[MonthGroup[T], ...]:
    """`items` (already ordered) grouped by the month of their local date (D-067 keyset lists)."""
    groups: dict[str, list[T]] = {}
    for item in items:
        groups.setdefault(month_key(local_date_of(item)), []).append(item)
    return tuple(MonthGroup(key, tuple(found)) for key, found in groups.items())


def continues_month[T](groups: Sequence[MonthGroup[T]], anchor_date: str | None) -> bool:
    """True when the first group is the month of the previous page's last entry (`anchor_date`)."""
    return anchor_date is not None and bool(groups) and groups[0].key == month_key(anchor_date)
