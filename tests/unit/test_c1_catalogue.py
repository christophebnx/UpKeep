"""C1 criteria checked over the whole metric catalogue, plus seeded property-style round trips
(hypothesis is not a dependency: a fixed-seed generator replaces it)."""

from __future__ import annotations

import random
from datetime import date

import pytest

from upkeep.domain import goals, metrics, profile, units
from upkeep.domain.catalog import CatalogError
from upkeep.domain.provenance import UNKNOWN, Provenance, provenance_draft
from upkeep.domain.vocabulary import PROVENANCE_CONFIDENCES, PROVENANCE_METHODS, PROVENANCE_SOURCES

TODAY = "2026-12-16"
EVERY = pytest.mark.parametrize("metric", metrics.METRICS, ids=lambda metric: metric.key)
CATALOGUE_KINDS = (units.PERCENT, units.LENGTH, units.ENERGY, units.NUTRIENT, units.PACE)


def make(metric: metrics.MetricDefinition, target: str | None, **raw: object) -> goals.GoalDraft:
    performance = metric.family == metrics.PERFORMANCE
    values: dict[str, object] = {
        "raw_comparator": None,
        "exercise_id": 5 if performance else None,
        "raw_min_distance": "10" if metric.needs_min_distance else None,
        "raw_deadline": None,
        "raw_name": None,
        **raw,
    }
    return goals.goal_draft(metric, raw_target=target, today=TODAY, **values)  # type: ignore[arg-type]


def typed(metric: metrics.MetricDefinition, value: int) -> str:
    """`value` as the user types it for the metric's kind (a pace needs « m:ss »)."""
    return units.input_text(metric.kind, value)


def valid(metric: metrics.MetricDefinition, value: int = 100) -> int:
    """`value`, or the lower bound of the metric's plausible range when it is below it (D-114)."""
    return max(value, metric.value_range[0]) if metric.value_range else value


def refusal(metric: metrics.MetricDefinition, code: str) -> str:
    """The code of a value out of bounds: the range code when the metric has a range (D-114)."""
    return f"out_of_range_{metric.kind}" if metric.value_range else code


def problems(metric: metrics.MetricDefinition, target: str | None, **raw: object) -> set[tuple[str, str]]:
    with pytest.raises(CatalogError) as error:
        make(metric, target, **raw)
    return {(problem.field, problem.code) for problem in error.value.problems}


@EVERY
def test_every_metric_accepts_a_valid_goal_in_its_canonical_unit(metric: metrics.MetricDefinition) -> None:
    value = valid(metric, 120)
    draft = make(metric, units.input_text(metric.kind, value))
    assert draft.target_value == value
    assert draft.comparator == metric.comparators[0]
    assert draft.metric_key == metric.key
    assert (draft.min_distance_m is not None) == metric.needs_min_distance
    assert (draft.exercise_id is not None) == (metric.family == metrics.PERFORMANCE)


@EVERY
@pytest.mark.parametrize("target", [None, "", "  "])
def test_every_metric_requires_a_target(metric: metrics.MetricDefinition, target: str | None) -> None:
    assert problems(metric, target) == {("target", "required")}


@EVERY
@pytest.mark.parametrize(
    ("target", "code"), [("zero", "must_be_positive"), ("abc", None), ("-3", "negative")]
)
def test_every_metric_refuses_bad_targets(
    metric: metrics.MetricDefinition, target: str, code: str | None
) -> None:
    found = problems(metric, typed(metric, 0) if target == "zero" else target)
    assert len(found) == 1
    field, got = next(iter(found))
    assert field == "target"
    if code:
        assert got == (refusal(metric, code) if target == "zero" else code)


@EVERY
def test_every_metric_refuses_a_target_above_the_maximum(metric: metrics.MetricDefinition) -> None:
    too_big = units.input_text(metric.kind, units.MAX_VALUE)
    if metric.value_range:
        assert problems(metric, too_big) == {("target", refusal(metric, "too_large"))}
    elif metric.kind == units.PERCENT:
        assert problems(metric, too_big) == {("target", "percent_too_large")}
    else:
        assert make(metric, too_big).target_value == units.MAX_VALUE
        assert problems(metric, typed(metric, 10**12)) == {("target", "too_large")}


@EVERY
def test_every_metric_refuses_a_comparator_it_does_not_allow(metric: metrics.MetricDefinition) -> None:
    for comparator in metrics.BOTH:
        if len(metric.comparators) == 1:
            assert (
                make(metric, typed(metric, valid(metric)), raw_comparator=comparator).comparator
                == metric.comparators[0]
            )
        elif comparator in metric.comparators:
            assert (
                make(metric, typed(metric, valid(metric)), raw_comparator=comparator).comparator == comparator
            )
    if len(metric.comparators) > 1:
        assert problems(metric, typed(metric, valid(metric)), raw_comparator="equal") == {
            ("comparator", "invalid_choice")
        }


@EVERY
def test_exercise_and_minimum_distance_belong_to_the_right_metrics(metric: metrics.MetricDefinition) -> None:
    performance = metric.family == metrics.PERFORMANCE
    if performance:
        assert ("exercise", "exercise_required") in problems(
            metric, typed(metric, valid(metric)), exercise_id=None
        )
    if not performance:
        assert problems(metric, typed(metric, valid(metric)), exercise_id=3) == {
            ("exercise", "invalid_choice")
        }
    if metric.needs_min_distance:
        assert problems(metric, typed(metric, valid(metric)), raw_min_distance=None) == {
            ("min_distance", "required")
        }
        assert problems(metric, typed(metric, valid(metric)), raw_min_distance="0") == {
            ("min_distance", "must_be_positive")
        }
    else:
        assert problems(metric, typed(metric, valid(metric)), raw_min_distance="10") == {
            ("min_distance", "invalid_choice")
        }


QUANTITIES = ("reps", "weight", "distance", "duration")


@pytest.mark.parametrize("metric", metrics.of_family(metrics.PERFORMANCE), ids=lambda metric: metric.key)
@pytest.mark.parametrize(
    "have", [(), *((q,) for q in QUANTITIES), ("reps", "weight"), ("distance", "duration")]
)
def test_check_exercise_over_the_performance_metrics(
    metric: metrics.MetricDefinition, have: tuple[str, ...]
) -> None:
    if metrics.allows(metric, have):
        goals.check_exercise(metric, have, False, exercise_id=1)
        return
    with pytest.raises(CatalogError) as error:
        goals.check_exercise(metric, have, False, exercise_id=1)
    (problem,) = error.value.problems
    assert (problem.field, problem.code) == ("exercise", "exercise_not_allowed")
    assert set(problem.params["needs"]) == metric.needs  # type: ignore[index]


def test_the_named_goals_of_the_milestone() -> None:
    weight = make(metrics.get("body.weight"), "85")
    fat = make(metrics.get("body.body_fat"), "20")
    pace = make(metrics.get("performance.best_pace"), "6:00", raw_min_distance="10")
    e1rm = make(metrics.get("performance.e1rm"), "100")
    assert (weight.comparator, weight.target_value) == ("at_most", 85_000)
    assert (fat.comparator, fat.target_value) == ("at_most", 200)
    assert (pace.comparator, pace.target_value, pace.min_distance_m) == ("at_most", 360, 10_000)
    assert (e1rm.comparator, e1rm.target_value) == ("at_least", 100_000)


@pytest.mark.parametrize(
    ("kind", "text", "code"),
    [
        (units.PACE, "6:60", "bad_duration"),
        (units.PACE, "", "bad_pace"),
        (units.PACE, "6", "bad_pace"),
        (units.PACE, "360", "bad_pace"),
        (units.PACE, "-6:00", "negative"),
        (units.PACE, "6::00", "bad_duration"),
        (units.PERCENT, "", "not_a_number"),
        (units.PERCENT, "1e3", "not_a_number"),
        (units.PERCENT, "٣", "not_a_number"),
        (units.LENGTH, "-0", "negative"),
        (units.ENERGY, "1 000", "not_a_number"),
        (units.NUTRIENT, "99999999,9", "too_large"),
    ],
)
def test_more_unit_refusals(kind: str, text: str, code: str) -> None:
    with pytest.raises(units.UnitError) as error:
        units.parse(kind, text)
    assert error.value.code == code


@pytest.mark.parametrize(
    ("kind", "text", "value"),
    [
        (units.PERCENT, " 20 ", 200),
        (units.PERCENT, "20.5", 205),
        (units.PERCENT, "100", 1000),
        (units.PERCENT, "0,1", 1),
        (units.PACE, "1:00:00", 3600),
        (units.PACE, "5:59", 359),
        (units.LENGTH, "0,1", 1),
        (units.NUTRIENT, "0,001", 1),
    ],
)
def test_more_unit_parses(kind: str, text: str, value: int) -> None:
    assert units.parse(kind, text) == value


@pytest.mark.parametrize("kind", CATALOGUE_KINDS)
def test_seeded_round_trip_of_random_canonical_values(kind: str) -> None:
    generator = random.Random(20261216)
    values = [generator.randint(0, units.MAX_VALUE) for _ in range(300)]
    values += [generator.randint(0, 5000) for _ in range(300)]
    for value in values:
        assert units.parse(kind, units.input_text(kind, value)) == value
        assert units.parse(kind, units.format(kind, value).number_text) == value


def test_display_units_of_the_milestone() -> None:
    assert units.format(units.WEIGHT, 85_000).number_text == "85"
    assert units.format(units.WEIGHT, 85_000).unit_key == units.UNIT_KG
    assert (units.format(units.PERCENT, 200).number_text, units.format(units.PERCENT, 200).unit_key) == (
        "20",
        units.UNIT_PERCENT,
    )
    assert units.format(units.DISTANCE, 10_000).number_text == "10"
    assert units.format(units.DISTANCE, 10_000).unit_key == units.UNIT_KM
    assert units.format(units.DISTANCE, 950).unit_key == units.UNIT_M
    assert units.format(units.PACE, 360).number_text == "6:00"
    assert units.format(units.PACE, 360).unit_key == units.UNIT_PACE


def test_every_provenance_key_is_accepted_and_others_refused() -> None:
    every = {
        "sources": PROVENANCE_SOURCES,
        "methods": PROVENANCE_METHODS,
        "confidences": PROVENANCE_CONFIDENCES,
    }
    for source in PROVENANCE_SOURCES:
        for method in PROVENANCE_METHODS:
            for confidence in PROVENANCE_CONFIDENCES:
                found: list = []
                assert provenance_draft(found, source, method, confidence, **every) == Provenance(
                    source, method, confidence
                )
                assert found == []
    found = []
    assert provenance_draft(found, None, None, None, **every) == UNKNOWN
    assert UNKNOWN.is_unknown and not Provenance(confidence="low").is_unknown
    found = []
    assert provenance_draft(found, "Manual", "x", "LOW", **every).is_unknown
    assert {(p.field, p.code) for p in found} == {
        ("source", "invalid_choice"),
        ("method", "invalid_choice"),
        ("confidence", "invalid_choice"),
    }


@pytest.mark.parametrize("metric", [m for m in metrics.METRICS if m.methods], ids=lambda m: m.key)
def test_metric_methods_are_valid_provenance_methods(metric: metrics.MetricDefinition) -> None:
    assert set(metric.methods) <= set(PROVENANCE_METHODS)


@pytest.mark.parametrize(
    ("height", "ok"),
    [("100", True), ("99,9", False), ("250", True), ("250,1", False), ("0", False), ("175,5", True)],
)
def test_height_bounds(height: str, ok: bool) -> None:
    if ok:
        assert profile.profile_draft(height, None, None, None, TODAY).height_mm is not None
    else:
        with pytest.raises(CatalogError):
            profile.profile_draft(height, None, None, None, TODAY)


@pytest.mark.parametrize(
    ("factor", "value"), [("1", 100), ("1,00", 100), ("1.2", 120), ("1,5", 150), ("1,50", 150)]
)
def test_factor_bounds_and_separators(factor: str, value: int) -> None:
    assert profile.profile_draft(None, None, None, factor, TODAY).factor == value


@pytest.mark.parametrize(
    ("birth", "ok"),
    [
        ("2016-12-16", True),
        ("2016-12-17", False),
        ("1906-12-16", True),
        ("1906-12-15", True),
        ("1905-12-16", False),
        ("2026-12-16", False),
        ("2026-12-17", False),
        ("2016-02-30", False),
    ],
)
def test_birth_date_bounds(birth: str, ok: bool) -> None:
    if ok:
        assert profile.profile_draft(None, birth, None, None, TODAY).birth_date is not None
    else:
        with pytest.raises(CatalogError):
            profile.profile_draft(None, birth, None, None, TODAY)


def test_clearing_values_maps_to_none_settings() -> None:
    full = profile.profile_draft("175", "1979-03-12", "female", "1,3", TODAY)
    assert all(value is not None for value in profile.to_settings(full).values())
    cleared = profile.profile_draft("", "", "", "", TODAY)
    assert cleared == profile.Profile()
    assert profile.to_settings(cleared) == dict.fromkeys(profile.SETTING_KEYS)
    stored = {key: value for key, value in profile.to_settings(full).items() if value is not None}
    assert profile.from_settings(stored) == full
    assert profile.from_settings({}) == profile.Profile()


@pytest.mark.parametrize(
    "stored",
    [
        {profile.HEIGHT_KEY: "-5"},
        {profile.HEIGHT_KEY: "999"},
        {profile.HEIGHT_KEY: "2501"},
        {profile.HEIGHT_KEY: "17.5"},
        {profile.FACTOR_KEY: "99"},
        {profile.FACTOR_KEY: "151"},
        {profile.FACTOR_KEY: "1e2"},
        {profile.SEX_KEY: "other"},
        {profile.BIRTH_DATE_KEY: "junk"},
    ],
)
def test_out_of_range_stored_text_reads_as_not_given(stored: dict[str, str]) -> None:
    assert profile.from_settings(stored) == profile.Profile()


def test_seeded_profile_round_trip() -> None:
    generator = random.Random(7)
    for _ in range(200):
        given = profile.Profile(
            generator.choice([None, generator.randint(1000, 2500)]),
            generator.choice([None, date(generator.randint(1910, 2015), generator.randint(1, 12), 15)]),
            generator.choice([None, *profile.SEXES]),
            generator.choice([None, generator.randint(100, 150)]),
        )
        stored = {k: v for k, v in profile.to_settings(given).items() if v is not None}
        assert profile.from_settings(stored) == given
