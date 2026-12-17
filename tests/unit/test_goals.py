"""Goal rules (D-103)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from upkeep.domain import goals, metrics
from upkeep.domain.catalog import CatalogError
from upkeep.domain.goals import GoalDraft

TODAY = "2026-12-16"
WEIGHT = metrics.get("body.weight")
FAT = metrics.get("body.body_fat")
E1RM = metrics.get("performance.e1rm")
PACE = metrics.get("performance.best_pace")
PROTEIN = metrics.get("nutrition.protein")


def draft(metric: metrics.MetricDefinition, **raw: object) -> GoalDraft:
    values: dict[str, object] = {
        "raw_comparator": None,
        "raw_target": "85",
        "exercise_id": None,
        "raw_min_distance": None,
        "raw_deadline": None,
        "raw_name": None,
        **raw,
    }
    return goals.goal_draft(metric, today=TODAY, **values)  # type: ignore[arg-type]


def refused(metric: metrics.MetricDefinition, **raw: object) -> list[tuple[str, str]]:
    with pytest.raises(CatalogError) as error:
        draft(metric, **raw)
    return [(problem.field, problem.code) for problem in error.value.problems]


def test_valid_goal_of_each_family() -> None:
    assert draft(WEIGHT, raw_deadline="2027-06-30") == GoalDraft(
        "body.weight", "at_most", 85000, None, None, "2027-06-30", None
    )
    assert draft(FAT, raw_comparator="at_least", raw_target="20,5").target_value == 205
    assert draft(E1RM, raw_target="100", exercise_id=7) == GoalDraft(
        "performance.e1rm", "at_least", 100000, 7, None, None, None
    )
    pace = draft(PACE, raw_target="6:00", exercise_id=3, raw_min_distance="10", raw_name=" 10 km en 1 h ")
    assert (pace.target_value, pace.min_distance_m, pace.name, pace.comparator) == (
        360,
        10000,
        "10 km en 1 h",
        "at_most",
    )
    assert draft(PROTEIN, raw_target="150").comparator == "at_least"
    assert draft(PROTEIN, raw_target="150").target_value == 150000


def test_a_single_comparator_is_imposed() -> None:
    assert draft(E1RM, raw_comparator="at_most", exercise_id=1).comparator == "at_least"
    pace = draft(PACE, raw_comparator="at_least", exercise_id=1, raw_target="6:00", raw_min_distance="1")
    assert pace.comparator == "at_most"


def test_target_refusals() -> None:
    assert refused(WEIGHT, raw_target="") == [("target", "required")]
    assert refused(WEIGHT, raw_target="0") == [("target", "out_of_range_weight")]
    assert refused(E1RM, raw_target="0", exercise_id=1) == [("target", "must_be_positive")]
    assert refused(WEIGHT, raw_target="abc") == [("target", "not_a_number")]
    assert refused(WEIGHT, raw_target="-5") == [("target", "negative")]
    assert refused(FAT, raw_target="75,1") == [("target", "out_of_range_percent")]
    assert draft(FAT, raw_target="75").target_value == 750
    assert refused(WEIGHT, raw_target="400,001") == [("target", "out_of_range_weight")]
    assert refused(WEIGHT, raw_target="19,5") == [("target", "out_of_range_weight")]
    assert draft(WEIGHT, raw_target="400").target_value == 400_000
    assert refused(E1RM, raw_target="1000001", exercise_id=1) == [("target", "too_large")]


def test_comparator_not_allowed() -> None:
    assert refused(WEIGHT, raw_comparator="sideways") == [("comparator", "invalid_choice")]


def test_exercise_rules() -> None:
    assert refused(E1RM) == [("exercise", "exercise_required")]
    assert refused(WEIGHT, exercise_id=3) == [("exercise", "invalid_choice")]


def test_min_distance_rules() -> None:
    assert refused(PACE, raw_target="6:00", exercise_id=1) == [("min_distance", "required")]
    assert refused(PACE, raw_target="6:00", exercise_id=1, raw_min_distance="0") == [
        ("min_distance", "must_be_positive")
    ]
    assert refused(PACE, raw_target="6:00", exercise_id=1, raw_min_distance="x") == [
        ("min_distance", "not_a_number")
    ]
    assert draft(PACE, raw_target="6:00", exercise_id=1, raw_min_distance="500 m").min_distance_m == 500
    assert refused(E1RM, exercise_id=1, raw_min_distance="10") == [("min_distance", "invalid_choice")]


def test_deadline_rules() -> None:
    assert refused(WEIGHT, raw_deadline="30/06/2027") == [("deadline", "bad_date")]
    assert refused(WEIGHT, raw_deadline="2026-12-15") == [("deadline", "deadline_past")]
    assert draft(WEIGHT, raw_deadline="2026-12-16").deadline == "2026-12-16"
    assert draft(WEIGHT, raw_deadline="2026-01-01", previous_deadline="2026-01-01").deadline == "2026-01-01"
    assert refused(WEIGHT, raw_deadline="2026-01-02", previous_deadline="2026-01-01") == [
        ("deadline", "deadline_past")
    ]


def test_name_rules_and_several_problems_at_once() -> None:
    assert refused(WEIGHT, raw_name="x" * 61) == [("name", "too_long")]
    assert draft(WEIGHT, raw_name="  ").name is None
    assert refused(E1RM, raw_target="", raw_deadline="x", raw_name="y" * 61) == [
        ("target", "required"),
        ("exercise", "exercise_required"),
        ("deadline", "bad_date"),
        ("name", "too_long"),
    ]


def test_check_exercise() -> None:
    def check(
        metric: metrics.MetricDefinition, quantities: set[str], archived: bool = False, **ids: int
    ) -> list[str]:
        try:
            goals.check_exercise(
                metric,
                quantities,
                archived,
                exercise_id=ids.get("exercise_id", 1),
                current_id=ids.get("current_id"),
            )
        except CatalogError as error:
            return [problem.code for problem in error.problems]
        return []

    assert check(PACE, {"distance"}) == ["exercise_not_allowed"]
    assert check(PACE, {"distance", "duration"}) == []
    assert check(E1RM, {"reps"}) == ["exercise_not_allowed"]
    assert check(E1RM, {"reps", "weight"}) == []
    assert check(E1RM, {"reps", "weight"}, archived=True) == ["exercise_unavailable"]
    assert check(E1RM, {"reps", "weight"}, archived=True, current_id=1) == []
    with pytest.raises(CatalogError) as error:
        goals.check_exercise(PACE, {"duration"}, False, exercise_id=1)
    assert error.value.problems[0].params == {"needs": ("duration", "distance")}


def test_check_status() -> None:
    assert [goals.check_status(status) for status in ("active", "reached", "abandoned")] == [
        "active",
        "reached",
        "abandoned",
    ]
    for bad in (None, "", "done"):
        with pytest.raises(CatalogError):
            goals.check_status(bad)


@dataclass(frozen=True)
class Item:
    metric_key: str
    status: str = "active"
    deadline: str | None = None
    created_at: str = "2026-01-01T00:00:00Z"
    status_changed_at: str | None = None


def test_grouped_order_and_empty_families() -> None:
    items = [
        Item("body.weight", deadline=None, created_at="2026-01-02T00:00:00Z"),
        Item("body.weight", deadline="2027-01-01"),
        Item("body.waist", deadline="2026-12-31"),
        Item("body.weight", status="reached", status_changed_at="2026-05-01T00:00:00Z"),
        Item("body.weight", status="abandoned", status_changed_at="2026-06-01T00:00:00Z"),
        Item("performance.e1rm"),
    ]
    body, performance, nutrition = goals.grouped(items)
    assert [group.family for group in (body, performance, nutrition)] == ["body", "performance", "nutrition"]
    assert [(g.metric_key, g.deadline) for g in body.active] == [
        ("body.waist", "2026-12-31"),
        ("body.weight", "2027-01-01"),
        ("body.weight", None),
    ]
    assert [g.status for g in body.closed] == ["abandoned", "reached"]
    assert len(performance.active) == 1 and not performance.is_empty
    assert nutrition.is_empty


def test_check_creatable_refuses_nutrition_only() -> None:
    for metric in (WEIGHT, FAT, PACE):
        goals.check_creatable(metric)
    with pytest.raises(CatalogError) as error:
        goals.check_creatable(PROTEIN)
    assert [(p.field, p.code) for p in error.value.problems] == [("metric_key", "nutrition_in_plan")]
    for metric in metrics.of_family(metrics.NUTRITION):
        with pytest.raises(CatalogError):
            goals.check_creatable(metric)
