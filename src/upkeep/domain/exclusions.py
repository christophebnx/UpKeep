"""Food exclusion rules (N4, D-153): an exclusion's draft, term matching against names and
aliases, and the match of a food and of the ingredients of a recipe. Refusals are
`catalog.CatalogError` (codes map to `catalog.error.*` strings in `web/`).
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from upkeep.domain.catalog import Problem, choice_input, raise_if, text_input
from upkeep.domain.text import normalise
from upkeep.domain.vocabulary import EXCLUSION_KINDS

TERM_MAX = 60
REFUSED = "refused"
LIMITED = "limited"


@dataclass(frozen=True)
class ExclusionDraft:
    """A valid exclusion: exactly one of a food id and a term, and its kind."""

    food_id: int | None
    term: str | None
    kind: str


def exclusion_kind(raw: str | None) -> str:
    """Validate a typed kind (`required` / `invalid_choice` on `kind`, `CatalogError`)."""
    problems: list[Problem] = []
    kind = choice_input(problems, "kind", raw, EXCLUSION_KINDS)
    raise_if(problems)
    assert kind is not None
    return kind


def exclusion_draft(
    food_id: int | None,
    raw_term: str | None,
    raw_kind: str | None,
    *,
    taken_food_ids: Collection[int],
    taken_terms: Collection[str],
) -> ExclusionDraft:
    """Validate an exclusion form: a kind, and a food or a term of 1 to 60 characters (never
    both, `exclusion_target_required` / `exclusion_target_both`), not already excluded
    (`exclusion_taken`, terms compared after `normalise`)."""
    problems: list[Problem] = []
    kind = choice_input(problems, "kind", raw_kind, EXCLUSION_KINDS)
    term = text_input(problems, "term", raw_term, TERM_MAX, required=False)
    if food_id is None and term is None:
        problems.append(Problem("term", "exclusion_target_required"))
    if food_id is not None and term is not None:
        problems.append(Problem("term", "exclusion_target_both"))
    if food_id is not None and food_id in taken_food_ids:
        problems.append(Problem("food_id", "exclusion_taken"))
    if term is not None and normalise(term) in {normalise(taken) for taken in taken_terms}:
        problems.append(Problem("term", "exclusion_taken"))
    raise_if(problems)
    assert kind is not None
    return ExclusionDraft(food_id, term, kind)


def term_matches(term: str, label: str) -> bool:
    """True when each word of `term` is a prefix of consecutive words of `label`, both after
    `normalise`: « porc » matches « Côte de porc » and « porcs »; a false warning is cheaper than
    a missed refused food (D-153)."""
    wanted = normalise(term).split()
    words = normalise(label).split()
    if not wanted or len(wanted) > len(words):
        return False
    return any(
        all(word.startswith(part) for word, part in zip(words[start:], wanted, strict=False))
        for start in range(len(words) - len(wanted) + 1)
    )


@dataclass(frozen=True)
class Exclusion:
    """A live exclusion: a food id or a term, and its kind."""

    id: int
    food_id: int | None
    term: str | None
    kind: str


@dataclass(frozen=True)
class Labelled:
    """A food and its labels: its name, then its aliases."""

    food_id: int
    labels: tuple[str, ...]


@dataclass(frozen=True)
class Match:
    """The exclusion that hits a food: its kind and id, and `via`, the name of the ingredient
    that carries it (None for a direct match)."""

    kind: str
    exclusion_id: int
    via: str | None


def _hits(exclusion: Exclusion, food: Labelled) -> bool:
    if exclusion.food_id is not None:
        return exclusion.food_id == food.food_id
    assert exclusion.term is not None
    return any(term_matches(exclusion.term, label) for label in food.labels)


def match(
    exclusions: Sequence[Exclusion], food: Labelled, ingredients: Sequence[Labelled] = ()
) -> Match | None:
    """The exclusion hitting `food` or one of its `ingredients`: `refused` before `limited`, then a
    direct match before an ingredient one, then the lowest id."""
    candidates: list[tuple[int, int, int, Match]] = []
    for exclusion in exclusions:
        rank = EXCLUSION_KINDS.index(exclusion.kind)
        if _hits(exclusion, food):
            candidates.append((rank, 0, exclusion.id, Match(exclusion.kind, exclusion.id, None)))
            continue
        for ingredient in ingredients:
            if _hits(exclusion, ingredient):
                via = Match(exclusion.kind, exclusion.id, ingredient.labels[0])
                candidates.append((rank, 1, exclusion.id, via))
                break
    return min(candidates, key=lambda item: item[:3])[3] if candidates else None
