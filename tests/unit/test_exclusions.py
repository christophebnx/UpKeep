"""Food exclusion rules: draft, term matching, matches (D-153)."""

from __future__ import annotations

import pytest

from upkeep.domain.catalog import CatalogError
from upkeep.domain.exclusions import (
    Exclusion,
    Labelled,
    exclusion_draft,
    exclusion_kind,
    match,
    term_matches,
)


@pytest.mark.parametrize(
    ("term", "label", "expected"),
    [
        ("porc", "Côte de porc", True),
        ("PORC", "porcs", True),
        ("pain de mie", "Pain de mie complet", True),
        ("pain mie", "Pain de mie", False),
        ("ail", "ailes de poulet", True),
        ("lait", "Cafe", False),
        ("", "Lait", False),
    ],
)
def test_term_matches(term: str, label: str, expected: bool) -> None:
    assert term_matches(term, label) is expected


def _codes(**kwargs: object) -> set[tuple[str, str]]:
    with pytest.raises(CatalogError) as raised:
        exclusion_draft(**kwargs)  # type: ignore[arg-type]
    return {(p.field, p.code) for p in raised.value.problems}


def test_draft_rules() -> None:
    taken = {"taken_food_ids": {5}, "taken_terms": ["Porc"]}
    ok = exclusion_draft(None, " porc fumé ", "refused", taken_food_ids=(), taken_terms=())
    assert (ok.term, ok.kind) == ("porc fumé", "refused")
    assert _codes(food_id=None, raw_term="", raw_kind="refused", **taken) == {
        ("term", "exclusion_target_required")
    }
    assert ("term", "exclusion_target_both") in _codes(food_id=1, raw_term="x", raw_kind="refused", **taken)
    assert _codes(food_id=5, raw_term=None, raw_kind="refused", **taken) == {("food_id", "exclusion_taken")}
    assert _codes(food_id=None, raw_term="PORC", raw_kind="limited", **taken) == {("term", "exclusion_taken")}
    assert _codes(food_id=1, raw_term=None, raw_kind="no", **taken) == {("kind", "invalid_choice")}
    assert ("term", "too_long") in _codes(food_id=None, raw_term="x" * 61, raw_kind="limited", **taken)


def test_match_priorities() -> None:
    food = Labelled(1, ("Lardons fumés", "porc fumé"))
    recipe = Labelled(9, ("Quiche",))
    exclusions = [
        Exclusion(1, None, "porc", "limited"),
        Exclusion(2, 1, None, "refused"),
        Exclusion(3, None, "quiche", "refused"),
    ]
    assert match(exclusions, food) == match(exclusions[1:2], food)
    assert match(exclusions[:1], food).via is None  # type: ignore[union-attr]
    via = match(exclusions[:2], recipe, [food])
    assert via is not None and (via.kind, via.via) == ("refused", "Lardons fumés")
    direct = match(exclusions, recipe, [food])
    assert direct is not None and direct.exclusion_id == 3
    assert match(exclusions[2:], food) is None
    only = match(
        [Exclusion(1, None, "porc", "limited"), Exclusion(3, None, "quiche", "limited")], recipe, [food]
    )
    assert only is not None and only.exclusion_id == 3 and only.via is None


@pytest.mark.parametrize("kind", ["refused", "limited"])
def test_exclusion_kind_accepts_the_valid_kinds(kind: str) -> None:
    assert exclusion_kind(kind) == kind


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (None, "required"),
        ("", "required"),
        ("banned", "invalid_choice"),
        ("Refused", "invalid_choice"),
        (" refused", "invalid_choice"),
    ],
)
def test_exclusion_kind_refusals(raw: str | None, code: str) -> None:
    with pytest.raises(CatalogError) as caught:
        exclusion_kind(raw)
    assert [(p.field, p.code) for p in caught.value.problems] == [("kind", code)]
