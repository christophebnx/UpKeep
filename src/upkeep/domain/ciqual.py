"""The CIQUAL import rules (N2, D-130 to D-132): which constituents feed which nutrient, how a
published value is read and rounded, how the foods of a release are checked, and the upsert plan.
Pure: the files are read by `storage/ciqual`, the rows written by `storage/foods`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from upkeep.domain import foods, units
from upkeep.domain.errors import DomainError
from upkeep.domain.text import is_digits

CONSTITUENTS: Mapping[str, str] = {
    "energy": "328",
    "protein": "25000",
    "carbohydrate": "31000",
    "sugars": "32000",
    "fat": "40000",
    "saturated_fat": "40302",
    "fibre": "34100",
    "salt": "10004",
}
"""Nutrient key -> CIQUAL `const_code` (energy in kcal, the others in g, per 100 g)."""
RELEASE_SETTING = "ciqual.release_date"
UNKNOWN_TEXTS = frozenset({"", "-", "traces"})
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_RELEASE_NAME = re.compile(r"alim_(\d{4})_(\d{2})_(\d{2})\.xml")
MG_PER_G = Decimal(units.KILO)


class CiqualError(DomainError):
    """The content of a CIQUAL file is refused; the message names the food and constituent."""


@dataclass(frozen=True)
class CiqualFood:
    """A food of a release: its code, its name as published and its nutrients per 100 g."""

    code: str
    name: str
    nutrients: foods.Nutrients


def food_code(raw: str) -> str:
    """The canonical code of a food (digits only, no leading zero or padding)."""
    text = raw.strip()
    if not is_digits(text):
        raise CiqualError(f"CIQUAL food code {raw!r} is not a number")
    return str(int(text))


def amount(raw: str, key: str, *, food: str, constituent: str) -> int | None:
    """A published value as canonical units (whole kcal for energy, mg otherwise), rounded half up.
    Empty, `-`, `traces` and `< x` are unknown (None); any other text, or a value above the
    per-100 g limit, is refused."""
    text = raw.strip()
    if text.casefold() in UNKNOWN_TEXTS or text.startswith("<"):
        return None
    if not _NUMBER.fullmatch(text):
        raise CiqualError(f"CIQUAL food {food}, constituent {constituent}: unreadable value {raw!r}")
    number = Decimal(text.replace(",", "."))
    energy = key == "energy"
    value = int((number if energy else number * MG_PER_G).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    limit = foods.ENERGY_MAX_KCAL if energy else foods.MASS_MAX_MG
    if value > limit:
        raise CiqualError(f"CIQUAL food {food}, constituent {constituent}: {raw.strip()} is above {limit}")
    return value


def _names(alims: Iterable[tuple[str, str]]) -> dict[str, str]:
    names: dict[str, str] = {}
    for raw_code, raw_name in alims:
        code, name = food_code(raw_code), raw_name.strip()
        if not name:
            raise CiqualError(f"CIQUAL food {code}: empty name")
        if code in names:
            raise CiqualError(f"CIQUAL food {code}: listed twice")
        names[code] = name
    if not names:
        raise CiqualError("CIQUAL file holds no food")
    return names


def _read_values(
    names: Mapping[str, str], values: Iterable[tuple[str, str, str]]
) -> dict[str, dict[str, int | None]]:
    by_constituent = {code: key for key, code in CONSTITUENTS.items()}
    found: dict[str, dict[str, int | None]] = {code: {} for code in names}
    for raw_food, raw_constituent, raw_value in values:
        code, constituent = food_code(raw_food), raw_constituent.strip()
        if code not in found:
            raise CiqualError(f"CIQUAL food {code}, constituent {constituent}: food not listed")
        key = by_constituent.get(constituent)
        if key is None:
            raise CiqualError(f"CIQUAL food {code}, constituent {constituent}: not a mapped constituent")
        if key in found[code]:
            raise CiqualError(f"CIQUAL food {code}, constituent {constituent}: listed twice")
        found[code][key] = amount(raw_value, key, food=code, constituent=constituent)
    return found


def foods_of(alims: Iterable[tuple[str, str]], values: Iterable[tuple[str, str, str]]) -> list[CiqualFood]:
    """The foods of a release from raw `(alim_code, name)` and `(alim_code, const_code, value)`
    texts. A mapped constituent missing for one food is unknown; missing everywhere is refused."""
    names = _names(alims)
    found = _read_values(names, values)
    for key, constituent in CONSTITUENTS.items():
        if not any(key in per_food for per_food in found.values()):
            raise CiqualError(f"CIQUAL constituent {constituent} ({key}) appears in no row")
    return [CiqualFood(code, name, foods.Nutrients.from_mapping(found[code])) for code, name in names.items()]


def release_date(file_name: str) -> str | None:
    """`YYYY-MM-DD` read from `alim_YYYY_MM_DD.xml`, or None when the name or the date is not valid."""
    match = _RELEASE_NAME.fullmatch(file_name)
    if match is None:
        return None
    try:
        return date(*(int(part) for part in match.groups())).isoformat()
    except ValueError:
        return None


@dataclass(frozen=True)
class ImportPlan:
    """What an import does: foods to create, `(id, food)` to update, counts of the others."""

    create: tuple[CiqualFood, ...]
    update: tuple[tuple[int, CiqualFood], ...]
    unchanged: int
    absent: int


def plan(
    incoming: Sequence[CiqualFood], existing: Mapping[str, tuple[int, str, foods.Nutrients]]
) -> ImportPlan:
    """The one upsert rule: a new code is created, a known code with another name or nutrients is
    updated, an equal one is unchanged, an existing code absent from the file is kept as is."""
    create: list[CiqualFood] = []
    update: list[tuple[int, CiqualFood]] = []
    unchanged = 0
    for item in incoming:
        known = existing.get(item.code)
        if known is None:
            create.append(item)
        elif (known[1], known[2]) != (item.name, item.nutrients):
            update.append((known[0], item))
        else:
            unchanged += 1
    present = {item.code for item in incoming}
    absent = sum(1 for code in existing if code not in present)
    return ImportPlan(tuple(create), tuple(update), unchanged, absent)
