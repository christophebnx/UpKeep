"""CIQUAL import rules (N2, D-131, D-132)."""

from __future__ import annotations

import pytest

from upkeep.domain import ciqual, foods, metrics
from upkeep.domain.ciqual import CiqualError, CiqualFood


def read(raw: str, key: str = "protein") -> int | None:
    return ciqual.amount(raw, key, food="1", constituent="25000")


def test_constituents_cover_every_nutrient() -> None:
    assert tuple(ciqual.CONSTITUENTS) == metrics.NUTRIENTS


@pytest.mark.parametrize(("raw", "code"), [(" 12 ", "12"), ("00012", "12")])
def test_food_code_is_canonical(raw: str, code: str) -> None:
    assert ciqual.food_code(raw) == code


@pytest.mark.parametrize("raw", ["", "1²", "a1", "-3"])
def test_food_code_refuses_non_digits(raw: str) -> None:
    with pytest.raises(CiqualError):
        ciqual.food_code(raw)


@pytest.mark.parametrize("raw", ["", " ", "-", "traces", " TRACES ", "< 0,5", "<0.01"])
def test_unknown_spellings(raw: str) -> None:
    assert read(raw) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("8,9", 8900), ("8.9", 8900), ("0,0005", 1), ("0,000499", 0), (" 12 ", 12000), ("100", 100000)],
)
def test_masses_in_mg_rounded_half_up(raw: str, expected: int) -> None:
    assert read(raw) == expected


def test_energy_rounded_to_whole_kcal() -> None:
    assert read("59,5", "energy") == 60
    assert read("59,4", "energy") == 59
    assert read("900", "energy") == 900


@pytest.mark.parametrize(
    ("raw", "key"), [("abc", "protein"), ("1,2,3", "protein"), ("100,001", "protein"), ("901", "energy")]
)
def test_unreadable_or_out_of_range_is_refused(raw: str, key: str) -> None:
    with pytest.raises(CiqualError):
        read(raw, key)


def values(*, skip: str | None = None) -> list[tuple[str, str, str]]:
    return [("1", code, "1") for key, code in ciqual.CONSTITUENTS.items() if key != skip]


def test_foods_of_reads_and_leaves_a_missing_constituent_unknown() -> None:
    rows = [*values(skip="salt"), ("2", "10004", "1")]
    found = ciqual.foods_of([(" 01 ", " Pain "), ("2", "Riz")], rows)
    assert [(f.code, f.name, f.nutrients.of("salt"), f.nutrients.of("energy")) for f in found] == [
        ("1", "Pain", None, 1),
        ("2", "Riz", 1000, None),
    ]


@pytest.mark.parametrize(
    ("alims", "rows"),
    [
        ([], values()),
        ([("1", " ")], values()),
        ([("1", "a"), ("01", "b")], values()),
        ([("1", "a")], [*values(), ("1", "328", "2")]),
        ([("1", "a")], [*values(), ("2", "328", "2")]),
        ([("1", "a")], values(skip="fibre")),
    ],
)
def test_foods_of_refusals(alims: list[tuple[str, str]], rows: list[tuple[str, str, str]]) -> None:
    with pytest.raises(CiqualError):
        ciqual.foods_of(alims, rows)


@pytest.mark.parametrize(
    ("name", "expected"),
    [("alim_2025_11_03.xml", "2025-11-03"), ("alim_2025_13_03.xml", None), ("alim_grp_2025.xml", None)],
)
def test_release_date(name: str, expected: str | None) -> None:
    assert ciqual.release_date(name) == expected


def test_plan() -> None:
    same = foods.Nutrients.from_mapping({"energy": 1})
    other = foods.Nutrients.from_mapping({"energy": 2})
    incoming = [
        CiqualFood("1", "a", same),
        CiqualFood("2", "b", same),
        CiqualFood("3", "c", other),
        CiqualFood("4", "d", same),
    ]
    existing = {"1": (10, "a", same), "2": (11, "B", same), "3": (12, "c", same), "9": (13, "z", same)}
    result = ciqual.plan(incoming, existing)
    assert [f.code for f in result.create] == ["4"]
    assert [(i, f.code) for i, f in result.update] == [(11, "2"), (12, "3")]
    assert (result.unchanged, result.absent) == (1, 1)


def test_check_copyable() -> None:
    from upkeep.domain.catalog import CatalogError

    foods.check_copyable(foods.CIQUAL, False)
    for source, archived in ((foods.MANUAL, False), (None, False), (foods.CIQUAL, True)):
        with pytest.raises(CatalogError):
            foods.check_copyable(source, archived)
