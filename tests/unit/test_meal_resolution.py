"""Resolution of parsed items against the reference (A1, D-163, D-164)."""

from __future__ import annotations

import pytest

from upkeep.domain import meal_resolution as res
from upkeep.domain.catalog import CatalogError
from upkeep.domain.meal_text import ExtractedItem, ExtractedPart, MealExtraction
from upkeep.domain.search import Candidate

BOWL = res.PortionFact(5, "un bol", "bol", 250)
LENTILS = res.FoodFacts("Lentilles", False, (), (BOWL,))
YOGURT = res.FoodFacts("Yaourt", False, (), (res.PortionFact(6, "pot", "pot", 125),))
RECIPE = res.FoodFacts("Bolognaise maison", True)


def part(name: str, quantity: float | None, unit: str | None) -> ExtractedPart:
    return ExtractedPart(name=name, quantity=quantity, unit=unit)


@pytest.mark.parametrize(
    ("name", "confidence"),
    [("lentilles", "high"), ("lentil", "medium"), ("lent", "medium"), ("zzz", None)],
)
def test_the_food_confidence_follows_the_tier(name: str, confidence: str | None) -> None:
    found = res.match_food(name, [Candidate(1, "Lentilles"), Candidate(2, "Pain")], [])
    assert (found.confidence if found else None) == confidence


def test_two_exact_matches_are_ambiguous() -> None:
    found = res.match_food(
        "bolo", [Candidate(1, "Bolognaise", ("bolo",)), Candidate(2, "Sauce", ("bolo",))], []
    )
    assert found is not None and found.confidence == "medium" and len(found.alternatives) == 1


@pytest.mark.parametrize(
    ("item", "facts", "expected"),
    [
        (part("riz", 200, "g"), LENTILS, (200, None, "high")),
        (part("riz", 1.5, "kg"), LENTILS, (1500, None, "high")),
        (part("lait", 250, "ml"), LENTILS, (250, None, "low")),
        (part("lait", 2, "dl"), LENTILS, None),
        (part("lentilles", 2, "bols"), LENTILS, None),
        (part("lentilles", 2, "bol"), LENTILS, (500, None, "high")),
        (part("lentilles", None, "un bol"), LENTILS, (250, None, "high")),
        (part("yaourt", 2, None), YOGURT, (250, None, "medium")),
        (part("lentilles", 1, None), res.FoodFacts("x", False, (), (BOWL, BOWL)), None),
        (part("bolo", 1.5, "assiette"), RECIPE, (None, 150, "medium")),
        (part("riz", 9999, "g"), LENTILS, None),
    ],
)
def test_quantities(
    item: ExtractedPart, facts: res.FoodFacts, expected: tuple[int | None, int | None, str] | None
) -> None:
    found = res.quantity_of(item, facts)
    assert (None if found is None else (found.grams, found.servings, found.confidence)) == expected


def test_a_single_bowl_keeps_its_portion_id_and_parts_are_low() -> None:
    assert res.quantity_of(part("lentilles", 1, "bol"), LENTILS).portion_id == 5  # type: ignore[union-attr]
    assert res.quantity_of(part("riz", 200, "g"), LENTILS, estimated=True).confidence == "low"  # type: ignore[union-attr]


def test_states() -> None:
    high, medium = res.FoodMatch(1, "high", ()), res.FoodMatch(1, "medium", ())
    q_high, q_medium, q_low = (res.Quantity(1, None, None, c) for c in ("high", "medium", "low"))
    assert res.state_of(high, q_high) == res.state_of(high, q_medium) == "ok"
    assert res.state_of(medium, q_high) == res.state_of(high, q_low) == "check"
    assert res.state_of(None, q_high) == res.state_of(high, None) == "unresolved"


def test_an_unknown_dish_resolves_its_parts_and_a_known_one_does_not() -> None:
    dish = ExtractedItem(
        name="pâtes bolognaise", quantity=1, unit="assiette", parts=[part("lentilles", 200, "g")]
    )
    extraction = MealExtraction(items=[dish])
    facts = {1: LENTILS, 2: RECIPE}
    unknown = res.resolve(extraction, [Candidate(1, "Lentilles")], facts, [])[0]
    assert unknown.food is None and [p.key for p in unknown.parts] == ["0.0"]
    assert unknown.parts[0].quantity.confidence == "low"  # type: ignore[union-attr]
    known = res.resolve(extraction, [Candidate(2, "Bolognaise maison", ("pâtes bolognaise",))], facts, [])[0]
    assert known.food is not None and known.parts == () and known.quantity.servings == 100  # type: ignore[union-attr]


def test_corrections() -> None:
    item = part("bolo", 2, "tranche")
    found = res.corrections(item, auto_food_id=None, final_food_id=1, final_grams=60, food=LENTILS)
    assert found.alias == "bolo" and found.portion == res.PortionCorrection("tranche", 30, None, None)
    rewrite = res.corrections(
        part("lentilles", 1, "bol"), auto_food_id=1, final_food_id=1, final_grams=300, food=LENTILS
    )
    assert rewrite.alias is None and rewrite.portion == res.PortionCorrection("un bol", 300, 5, 250)
    assert not res.corrections(
        part("lentilles", 1, "bol"), auto_food_id=1, final_food_id=1, final_grams=250, food=LENTILS
    )
    assert not res.corrections(
        part("x", 1, "g"), auto_food_id=None, final_food_id=1, final_grams=1, food=RECIPE
    ).portion


def test_the_commit_plan_refuses_what_it_must() -> None:
    extraction = MealExtraction(
        items=[ExtractedItem(name="plat", quantity=1, unit=None, parts=[part("a", 1, "g")]), part_item("b")]
    )

    def plan(*keys: str) -> tuple[str, str, list[res.CommitItem]]:
        body = res.CommitBody("2026-11-03", "lunch", tuple(res.CommitItem(k, 1) for k in keys))
        return res.commit_plan(extraction, body, "2026-11-03")

    assert plan("0.0", "1")[2][0].key == "0.0"
    for keys, code in (
        ((), "nothing_to_commit"),
        (("0", "0.0"), "dish_and_parts"),
        (("1", "1"), "invalid_choice"),
        (("7",), "invalid_choice"),
    ):
        with pytest.raises(CatalogError) as caught:
            plan(*keys)
        assert caught.value.problems[0].code == code


def part_item(name: str) -> ExtractedItem:
    return ExtractedItem(name=name, quantity=1, unit=None)


def _dish_extraction() -> MealExtraction:
    dish = ExtractedItem(
        name="Quiche", quantity=1, unit=None, parts=[part("pâte", 100, "g"), part("oeuf", 2, None)]
    )
    return MealExtraction(items=[part_item("Pain"), dish])


def test_part_at_reads_an_item_or_a_part_by_key() -> None:
    extraction = _dish_extraction()
    assert res.part_at(extraction, "0") == extraction.items[0]
    assert res.part_at(extraction, "1") == extraction.items[1]
    assert res.part_at(extraction, "1.0") == extraction.items[1].parts[0]  # type: ignore[index]
    assert res.part_at(extraction, "1.1") == extraction.items[1].parts[1]  # type: ignore[index]


@pytest.mark.parametrize("key", ["2", "1.2", "0.0", "", "a", "1.", ".1", "1.2.3", "-1", "100", "1.x"])
def test_part_at_unknown_keys_are_none(key: str) -> None:
    assert res.part_at(_dish_extraction(), key) is None


def test_resolve_part_matches_the_food_then_its_quantity() -> None:
    row = res.resolve_part("0", part("lentilles", 200, "g"), [Candidate(1, "Lentilles")], {1: LENTILS}, [])
    assert row.key == "0" and row.food is not None and row.food.food_id == 1
    assert row.quantity is not None and row.quantity.grams == 200 and row.quantity.confidence == "high"
    assert row.state == "ok" and row.parts == ()


def test_resolve_part_without_a_match_has_no_quantity() -> None:
    row = res.resolve_part("2.1", part("zzz", 1, "g"), [Candidate(1, "Lentilles")], {1: LENTILS}, [])
    assert (row.food, row.quantity, row.state) == (None, None, "unresolved")


def test_resolve_part_estimated_caps_the_quantity_at_low() -> None:
    row = res.resolve_part(
        "0.1", part("lentilles", 200, "g"), [Candidate(1, "Lentilles")], {1: LENTILS}, [], estimated=True
    )
    assert row.quantity is not None and row.quantity.confidence == "low" and row.state == "check"


def test_keys_of_lists_each_item_then_its_parts() -> None:
    assert res.keys_of(_dish_extraction()) == ["0", "1", "1.0", "1.1"]
    assert res.keys_of(MealExtraction(items=[])) == []


def test_matched_ids_cover_items_parts_and_alternatives_once() -> None:
    candidates = [
        Candidate(1, "Pain"),
        Candidate(2, "Pâte brisée", ("pâte",)),
        Candidate(3, "Oeuf"),
        Candidate(4, "Oeuf dur"),
    ]
    ids = res.matched_ids(_dish_extraction(), candidates, [])
    assert {1, 2, 3} <= set(ids)  # the item, then each part of the unknown dish
    assert len(ids) == len(set(ids))  # each id once
    assert res.matched_ids(_dish_extraction(), [Candidate(9, "Riz")], []) == []
