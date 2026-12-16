"""Fuzzy ranking (D-056)."""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from pathlib import Path

import pytest

from upkeep.domain import search
from upkeep.domain.search import Candidate, rank, score
from upkeep.domain.text import normalise

BENCH = Candidate(1, "Développé couché (barre)", ("DC", "Bench press"))
DUMBBELL = Candidate(2, "Développé couché haltères", ("DC haltères",))
SQUAT = Candidate(3, "Squat au rack (barre)", ("Back squat",))
SWING = Candidate(4, "Kettlebell swing", ("Swing", "KB swing"))
CANDIDATES = [BENCH, DUMBBELL, SQUAT, SWING]


@pytest.mark.parametrize(
    ("query", "text", "expected"),
    [
        ("developpe couche barre", "developpe couche barre", search.EXACT),
        ("devel", "developpe couche barre", search.PREFIX),
        ("couch dev", "developpe couche barre", search.TOKENS),
        ("dcb", "developpe couche barre", search.INITIALS),
        ("srb", "squat au rack barre", search.INITIALS),
        ("ouch", "developpe couche barre", search.SUBSTRING),
        ("devlope", "developpe couche barre", search.FUZZY),
        ("devlope cuche", "developpe couche barre", search.FUZZY),
        ("swnig", "kettlebell swing", 0),
        ("swign", "kettlebell swing", search.FUZZY),
        ("kettlebel swign", "kettlebell swing", search.FUZZY),
        ("zzz", "developpe couche barre", 0),
        ("d", "squat au rack barre", 0),
        ("x", "", 0),
    ],
)
def test_score_tiers(query: str, text: str, expected: int) -> None:
    assert score(query, text) == expected


def test_tokens_must_match_distinct_tokens() -> None:
    assert score("dev dev", "developpe couche") < search.TOKENS
    assert score("c d", "developpe couche") == search.TOKENS


def test_initials_skip_stop_words_and_need_two_letters() -> None:
    assert score("sr", "squat au rack barre") == search.INITIALS
    assert score("s", "squat au rack barre") == search.PREFIX
    assert score("q", "squat au rack barre") == search.SUBSTRING


@pytest.mark.parametrize(
    "query", ["DC", "dc", "bench", "Bench Press", "developpe", "DÉVELOPPÉ couché", "devlope"]
)
def test_roadmap_queries_find_the_bench_press(query: str) -> None:
    assert rank(query, CANDIDATES)[0] == BENCH.id


def test_best_text_of_a_candidate_counts() -> None:
    # « DC » is an exact alias of the bench press and only a prefix of « DC haltères »
    assert rank("dc", CANDIDATES) == [BENCH.id, DUMBBELL.id]


def test_ties_by_recent_then_name_then_id() -> None:
    twins = [Candidate(9, "B"), Candidate(8, "A"), Candidate(7, "A")]
    assert rank("", twins) == [7, 8, 9]
    assert rank("", twins, recent=[9]) == [9, 7, 8]
    assert rank("devel", CANDIDATES, recent=[DUMBBELL.id]) == [DUMBBELL.id, BENCH.id]


def test_empty_query_lists_everything_by_name_without_limit() -> None:
    many = [Candidate(i, f"Exercice {i:03d}") for i in range(30)]
    assert rank("  ", many) == list(range(30))


def test_limit() -> None:
    many = [Candidate(i, f"Exercice {i:03d}") for i in range(30)]
    assert len(rank("exercice", many)) == search.LIMIT
    assert rank("exercice", many, limit=3) == [0, 1, 2]


def test_no_match() -> None:
    assert rank("tapis", CANDIDATES) == []


@pytest.mark.parametrize(
    ("q", "text", "bound", "expected"),
    [
        ("abc", "abcdef", 1, 0),
        ("abd", "abcdef", 1, 1),
        ("xyz", "abcdef", 1, 2),
        ("devlope", "developpe", 2, 2),
    ],
)
def test_prefix_distance(q: str, text: str, bound: int, expected: int) -> None:
    assert search.prefix_distance(q, text, bound) == expected


# --- edge cases (tester, L2)


def test_punctuation_only_query_behaves_like_an_empty_one() -> None:
    assert rank("!!! ", CANDIDATES) == rank("", CANDIDATES)


def test_empty_query_puts_recent_first() -> None:
    assert rank("", CANDIDATES, recent=[4, 3])[:2] == [4, 3]


def test_query_is_folded_like_the_names() -> None:
    assert rank("DÉVELOPPÉ COUCHÉ", CANDIDATES)[:2] == rank("developpe couche", CANDIDATES)[:2]
    assert rank("kettlebell-swing", CANDIDATES)[0] == 4


def test_no_candidates() -> None:
    assert rank("dc", []) == []
    assert rank("", []) == []


def test_exact_alias_beats_a_name_prefix() -> None:
    swing = Candidate(10, "Swing russe")
    kb = Candidate(11, "Kettlebell swing", ("Swing",))
    assert rank("swing", [swing, kb]) == [11, 10]


def test_single_letter_query_matches_prefixes_only() -> None:
    assert set(rank("d", CANDIDATES)) == {1, 2}
    assert score("x", "developpe couche") == 0


def test_short_typo_is_not_fuzzy_matched() -> None:
    # tokens under four letters must prefix-match exactly
    assert score("dvc", "developpe couche") == 0


def test_prefix_distance_bounds() -> None:
    assert search.prefix_distance("", "abc", 1) == 0
    assert search.prefix_distance("abc", "", 1) == 2
    assert search.prefix_distance("developpe", "developpe", 2) == 0
    assert search.prefix_distance("xxxxxxxx", "developpe", 2) == 3


# --- foods (N1, D-123): the same ranking serves food names and aliases

DRY = Candidate(10, "Lentilles vertes, sèches")
COOKED = Candidate(11, "Lentilles vertes, cuites", ("lentilles",))
RICE = Candidate(12, "Riz basmati, cuit", ("pdt",))
FOODS = [DRY, COOKED, RICE]


@pytest.mark.parametrize("query", ["lentille", "LENTILLE", "lentilles vertes", "lentile"])
def test_both_lentil_foods_are_found_by_a_word(query: str) -> None:
    assert set(rank(query, FOODS)) == {10, 11}


def test_a_food_alias_ranks_above_a_name_prefix_and_ties_go_by_name() -> None:
    assert rank("lentilles", FOODS) == [11, 10]  # the alias is exact, the name only a prefix
    assert rank("pdt", FOODS) == [12]
    assert rank("lentille", FOODS) == [11, 10]  # same tier: cooked before dry by name


# --- the fuzzy-tier skip changes no result (D-123)

FIXTURE = Path(__file__).parent.parent / "fixtures" / "catalog" / "exercises.json"


def _reference_rank(
    query: str, candidates: list[Candidate], *, limit: int, recent: Sequence[int] = ()
) -> list[int]:
    """The ranking before the speed-up: every text scored through every tier."""
    q = normalise(query)
    order = {item: position for position, item in enumerate(recent)}
    scored = []
    for candidate in candidates:
        name = normalise(candidate.name)
        best = 1 if not q else max(score(q, text) for text in (name, *map(normalise, candidate.aliases)))
        if best > 0:
            scored.append((-best, order.get(candidate.id, len(order)), name, candidate.id))
    scored.sort()
    ids = [entry[3] for entry in scored]
    return ids if not q else ids[:limit]


def _exercise_candidates() -> list[Candidate]:
    items = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return [Candidate(i, item["name"], tuple(item.get("aliases", []))) for i, item in enumerate(items, 1)]


def _generated_foods(rng: random.Random) -> list[Candidate]:
    words = ["lentilles", "vertes", "poulet", "riz", "basmati", "cuit", "cru", "pomme", "terre", "yaourt"]
    return [
        Candidate(
            i, ", ".join(rng.sample(words, rng.randint(1, 4))), (rng.choice(words),) * rng.randint(0, 1)
        )
        for i in range(1, 400)
    ]


def _typo(word: str, rng: random.Random) -> str:
    if len(word) < 2 or rng.random() < 0.4:
        return word
    cut = rng.randrange(len(word))
    return rng.choice([word[:cut] + word[cut + 1 :], word[:cut] + "x" + word[cut:], word[: cut + 1]])


def test_skipping_the_fuzzy_tier_gives_the_reference_ranking() -> None:
    rng = random.Random(123)
    pools = [_exercise_candidates(), _generated_foods(rng)]
    for pool in pools:
        vocabulary = [w for c in pool for w in normalise(c.name).split()] or ["x"]
        for _ in range(300):
            words = [_typo(rng.choice(vocabulary), rng) for _ in range(rng.randint(1, 3))]
            query, limit = " ".join(words), rng.choice([1, 3, 5, 20, 50])
            recent = rng.sample([c.id for c in pool], 3)
            assert rank(query, pool, limit=limit, recent=recent) == _reference_rank(
                query, pool, limit=limit, recent=recent
            )


def test_rank_is_the_ids_of_ranked() -> None:
    rng = random.Random(77)
    pools = [_exercise_candidates(), _generated_foods(rng)]
    for pool in pools:
        vocabulary = [w for c in pool for w in normalise(c.name).split()]
        for _ in range(200):
            query = " ".join(_typo(rng.choice(vocabulary), rng) for _ in range(rng.randint(0, 3)))
            limit, recent = rng.choice([1, 5, 20, 50]), rng.sample([c.id for c in pool], 3)
            pairs = search.ranked(query, pool, limit=limit, recent=recent)
            assert rank(query, pool, limit=limit, recent=recent) == [i for i, _ in pairs]
            assert all(tier > 0 for _, tier in pairs)
            assert [t for _, t in pairs] == sorted((t for _, t in pairs), reverse=True)


def test_ranked_over_prepared_candidates_is_the_same() -> None:
    rng = random.Random(91)
    for pool in (_exercise_candidates(), _generated_foods(rng)):
        prepared = search.prepare(pool)
        vocabulary = [w for c in pool for w in normalise(c.name).split()]
        for _ in range(100):
            query = " ".join(_typo(rng.choice(vocabulary), rng) for _ in range(rng.randint(0, 3)))
            recent = rng.sample([c.id for c in pool], 3)
            assert search.ranked(query, prepared, recent=recent) == search.ranked(query, pool, recent=recent)
