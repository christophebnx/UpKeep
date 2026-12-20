"""Body measurement rules (B1, D-110 to D-113)."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pytest

from upkeep.domain import body, metrics
from upkeep.domain.catalog import CatalogError
from upkeep.domain.indicators import Point
from upkeep.domain.provenance import Provenance

TODAY = "2026-12-16"
WEIGHT = metrics.get("body.weight")
FAT = metrics.get("body.body_fat")
WAIST = metrics.get("body.waist")


def _codes(error: pytest.ExceptionInfo[CatalogError]) -> dict[str, str]:
    return {problem.field: problem.code for problem in error.value.problems}


def _draft(
    metric: metrics.MetricDefinition,
    value: str,
    day: str = TODAY,
    method: str = "",
    conf: str = "",
    note: str = "",
):
    return body.measurement_draft(metric, value, day, method, conf, note, today=TODAY)


def test_body_metric_refuses_other_families() -> None:
    assert body.body_metric("body.waist") is WAIST
    for key in ("performance.e1rm", "nope"):
        with pytest.raises(CatalogError) as error:
            body.body_metric(key)
        assert _codes(error) == {"metric": "unknown_metric"}


def test_unknown_provenance_is_accepted() -> None:
    draft = _draft(FAT, "31")
    assert draft.value == 310
    assert draft.provenance == Provenance()
    assert draft.provenance.is_unknown


def test_draft_per_kind() -> None:
    assert _draft(WEIGHT, "99,4", method="scale", conf="high").value == 99_400
    assert _draft(WAIST, "95,5", method="tape", note=" ok ").note == "ok"
    assert _draft(WAIST, "95,5").value == 955


def test_draft_accepts_the_range_limits() -> None:
    assert [_draft(WEIGHT, raw).value for raw in ("20", "400")] == [20_000, 400_000]
    assert [_draft(FAT, raw).value for raw in ("2", "75")] == [20, 750]
    assert [_draft(WAIST, raw).value for raw in ("20", "250")] == [200, 2500]


@pytest.mark.parametrize(
    ("metric", "value", "code"),
    [
        (WEIGHT, "", "required"),
        (WEIGHT, "abc", "not_a_number"),
        (WEIGHT, "0", "out_of_range_weight"),
        (WEIGHT, "999999", "out_of_range_weight"),
        (WEIGHT, "19,999", "out_of_range_weight"),
        (FAT, "75,1", "out_of_range_percent"),
        (FAT, "1,9", "out_of_range_percent"),
        (WAIST, "250,1", "out_of_range_length"),
        (WAIST, "19,9", "out_of_range_length"),
        (FAT, "20,55", "too_many_decimals"),
    ],
)
def test_value_refused(metric: metrics.MetricDefinition, value: str, code: str) -> None:
    with pytest.raises(CatalogError) as error:
        _draft(metric, value)
    assert _codes(error) == {"value": code}


def test_date_rules() -> None:
    assert _draft(WEIGHT, "80", day=TODAY).measured_on == TODAY
    for day, code in (("", "required"), ("16/12/2026", "bad_date"), ("2026-12-17", "date_in_future")):
        with pytest.raises(CatalogError) as error:
            _draft(WEIGHT, "80", day=day)
        assert _codes(error) == {"measured_on": code}


def test_method_confidence_note_and_several_problems() -> None:
    with pytest.raises(CatalogError) as error:
        _draft(FAT, "", method="tape", conf="sure", note="x" * 201)
    assert _codes(error) == {
        "value": "required",
        "method": "invalid_choice",
        "confidence": "invalid_choice",
        "note": "too_long",
    }
    with pytest.raises(CatalogError):
        _draft(WEIGHT, "80", method="tape")


def test_daily_values_mean_half_up_and_sorted() -> None:
    readings = [
        body.Reading("2026-12-02", 100_001, 1),
        body.Reading("2026-12-01", 80_000, 2),
        body.Reading("2026-12-02", 100_000, 3),
    ]
    assert body.daily_values(readings) == (Point("2026-12-01", 80_000), Point("2026-12-02", 100_001))
    assert body.daily_values([]) == ()


def test_trend_basics() -> None:
    assert body.trend([Point("2026-12-01", 80_000)]) == (Point("2026-12-01", 80_000),)
    two = body.trend([Point("2026-12-01", 80_000), Point("2026-12-02", 81_000)])
    assert two[1].value == 80_100
    assert body.trend([Point("2026-12-01", 5), Point("2026-12-09", 5)])[1].value == 5


def test_trend_gap_equals_daily_steps() -> None:
    gap = body.trend([Point("2026-12-01", 80_000), Point("2026-12-04", 82_000)])[1].value
    expected = 80_000 + (1 - 0.9**3) * 2_000
    assert gap == round(expected)
    daily = 80_000.0
    for _ in range(3):
        daily += 0.1 * (82_000 - daily)
    assert abs(gap - daily) <= 1
    long = body.trend([Point("2026-01-01", 0), Point("2026-01-31", 1_000_000)])[1].value
    assert long == round(1_000_000 * (1 - 0.9**30))


def test_trend_stays_within_inputs() -> None:
    rng = random.Random(7)
    for _ in range(50):
        values = [rng.randint(1, 200_000) for _ in range(rng.randint(1, 30))]
        points = [Point(f"2026-11-{index + 1:02d}", value) for index, value in enumerate(values)]
        for point in body.trend(points):
            assert min(values) <= point.value <= max(values)


@pytest.mark.parametrize(
    ("metric", "value", "direction", "expected"),
    [
        (WEIGHT, 99_400, "down", 99_300),
        (WEIGHT, None, "up", 100),
        (WEIGHT, None, "down", None),
        (FAT, 310, "up", 311),
        (WAIST, 955, "up", 960),
        (WEIGHT, 50, "down", 0),
    ],
)
def test_stepped_value(
    metric: metrics.MetricDefinition, value: int | None, direction: str, expected: int | None
) -> None:
    assert body.stepped_value(metric, value, direction) == expected


def test_step_text_moves_one_increment_and_keeps_unreadable_text() -> None:
    assert body.step_text(WEIGHT, "99,4", "down") == "99,3"
    assert body.step_text(WEIGHT, "99,4", "up") == "99,5"
    assert body.step_text(WEIGHT, "", "up") == "0,1"
    assert body.step_text(WEIGHT, "", "down") == ""
    assert body.step_text(WEIGHT, "abc", "up") == "abc"


def test_lean_mass() -> None:
    assert body.lean_mass_g(100_000, 310) == 69_000
    assert body.lean_mass_g(85_000, 200) == 68_000
    comp = body.composition(100_000, 310)
    assert (comp.lean_g, comp.fat_g) == (69_000, 31_000)


def test_coherence_worked_example() -> None:
    result = body.coherence(100_000, 310, 85_000, 200, None, TODAY)
    assert result.state == body.COHERENT
    assert (result.weight_change_g, result.lean_change_g, result.fat_change_g) == (-15_000, -1_000, -14_000)
    assert not result.is_flag


def test_coherence_gain_too_fast_and_boundary() -> None:
    fast = body.coherence(100_000, 310, 85_000, 120, "2027-03-16", TODAY)
    assert fast.state == body.LEAN_GAIN_TOO_FAST
    assert fast.is_flag
    assert fast.required_g_per_month is not None and 1_900 < fast.required_g_per_month < 2_000
    slow = body.coherence(100_000, 310, 85_000, 120, "2027-12-16", TODAY)
    assert slow.state == body.COHERENT


def test_coherence_exact_boundary() -> None:
    # 8 000 g over 487 days is exactly 500 g per 30.4375 days
    start = date(2026, 12, 16)
    days = 487
    gain = 8_000
    end = start + timedelta(days=days)
    assert body._gain_state(gain, end, start)[0] == body.COHERENT
    assert body._gain_state(gain + 1, end, start)[0] == body.LEAN_GAIN_TOO_FAST


def test_coherence_needs_time_past_deadline_loss_and_missing() -> None:
    needs = body.coherence(100_000, 310, 85_000, 120, None, TODAY)
    assert needs.state == body.LEAN_GAIN_NEEDS_TIME and needs.min_months == 12 and not needs.is_flag
    past = body.coherence(100_000, 310, 85_000, 120, "2026-01-01", TODAY)
    assert past.state == body.LEAN_GAIN_TOO_FAST
    loss = body.coherence(100_000, 310, 70_000, 250, None, TODAY)
    assert loss.state == body.LEAN_LOSS_LARGE and loss.is_flag
    assert body.coherence(100_000, 310, None, 200, None, TODAY).state == body.MISSING_GOAL
    assert body.coherence(None, None, 85_000, 200, None, TODAY).state == body.MISSING_MEASUREMENT


def test_display_rounding_is_one_helper_and_the_domain_stays_exact() -> None:
    assert body.rounded_to_step(99_801, 100) == 99_800 and body.rounded_to_step(99_950, 100) == 100_000
    assert body.rounded_to_step(99_849.9, 100) == 99_800 and body.rounded_to_step(99_850.0, 100) == 99_900
    odd = [Point("2026-12-01", 80_000), Point("2026-12-02", 80_333)]
    assert body.trend(odd)[1].value == 80_033
    mixed = body.composition(99_801, 313)
    assert (mixed.lean_g, mixed.fat_g, mixed.weight_g) == (68_563, 99_801 - 68_563, 99_801)
    assert mixed.lean_g % 100 != 0


def test_coherence_verdict_uses_exact_masses_not_the_display_rounding() -> None:
    # lean now 60 000 g, 3 % tolerance = 1 800 g; the goal lean is 58 199 g: a loss of 1 801 g.
    # Rounded to 0,1 kg the goal lean would be 58 200 g, a loss of exactly 1 800 g: not flagged.
    verdict = body.coherence(80_000, 250, 64_666, 100, None, TODAY)
    assert verdict.goal is not None and verdict.now is not None
    assert (verdict.now.lean_g, verdict.goal.lean_g, verdict.lean_change_g) == (60_000, 58_199, -1_801)
    assert verdict.state == body.LEAN_LOSS_LARGE and verdict.is_flag
    assert body.rounded_to_step(verdict.goal.lean_g, 100) == 58_200
    assert body.LEAN_LOSS_TOLERANCE_PERMILLE * 60_000 == (60_000 - 58_200) * 1000


def test_value_on_follows_the_b1_now_rule_as_of_a_day() -> None:
    from upkeep.domain.indicators import Point

    days = (Point("2026-12-01", 100_000), Point("2026-12-03", 99_000), Point("2026-12-10", 98_000))
    shown = body.trend(days)
    assert body.value_on(days, (), "2026-11-30") is None
    assert body.value_on(days, shown, "2026-12-02") == days[0]
    assert body.value_on(days, shown, "2026-12-03") == shown[1]
    assert body.value_on(days, shown, "2026-12-09") == shown[1]
    assert body.value_on(days, shown, "2026-12-31") == shown[2]
    assert body.value_on(days[:1], (), "2026-12-31") == days[0]


# --- measured change since a date (N8, D-344)


def _points(*pairs: tuple[str, int]) -> tuple[Point, ...]:
    return tuple(Point(day, value) for day, value in pairs)


def test_weight_changes_baseline_before_the_start_uses_the_trend() -> None:
    days = _points(("2026-11-18", 90_000), ("2026-11-20", 90_000), ("2026-11-25", 89_000))
    trended = body.trend(days)
    found = body.weight_changes(days, trended, "2026-11-21", "2026-12-01")
    assert found is not None
    assert found.baseline == trended[1]
    assert [p.local_date for p in found.points] == ["2026-11-25"]
    assert found.points[0].value == trended[2].value - trended[1].value


def test_weight_changes_baseline_inside_the_range_and_raw_single_day() -> None:
    days = _points(("2026-11-25", 90_000))
    found = body.weight_changes(days, (), "2026-11-21", "2026-12-01")
    assert found is not None and found.baseline == Point("2026-11-25", 90_000) and found.points == ()
    assert body.weight_changes(days, (), "2026-11-01", "2026-11-10") is None
    assert body.weight_changes((), (), "2026-11-01", "2026-11-10") is None


def test_weight_changes_stop_at_the_last_day() -> None:
    days = _points(("2026-11-20", 90_000), ("2026-11-22", 89_000), ("2026-12-05", 85_000))
    found = body.weight_changes(days, (), "2026-11-21", "2026-12-01")
    assert found is not None and [p.local_date for p in found.points] == ["2026-11-22"]


def test_fat_mass_changes_through_composition() -> None:
    weight = _points(("2026-11-20", 100_000), ("2026-11-25", 98_000))
    fat = _points(("2026-11-20", 300), ("2026-11-25", 290))
    found = body.fat_mass_changes(weight, (), fat, (), "2026-11-21", "2026-12-01")
    assert found is not None
    before = body.composition(100_000, 300).fat_g
    after = body.composition(98_000, 290).fat_g
    assert found.points == (Point("2026-11-25", after - before),)


def test_fat_mass_changes_skip_days_without_body_fat() -> None:
    weight = _points(("2026-11-20", 100_000), ("2026-11-25", 98_000))
    assert body.fat_mass_changes(weight, (), (), (), "2026-11-21", "2026-12-01") is None
    fat = _points(("2026-11-25", 290))
    found = body.fat_mass_changes(weight, (), fat, (), "2026-11-21", "2026-12-01")
    assert found is not None and found.points == ()
