"""Unit tests of `domain/goal_progress` (G1, D-180, D-183)."""

from upkeep.domain import goal_progress as rules
from upkeep.domain.foods import Amounts
from upkeep.domain.goal_progress import NutrientAdherence
from upkeep.domain.indicators import LoggedSet, Point, best_estimate, rm_table
from upkeep.domain.nutrition_plans import Judgement


def test_gap_rule() -> None:
    assert rules.gap("at_most", 100_000, 85_000) == rules.Gap(15_000, False)
    assert rules.gap("at_most", 80_000, 85_000) == rules.Gap(0, True)
    assert rules.gap("at_least", 95_000, 100_000) == rules.Gap(5_000, False)
    assert rules.gap("at_least", 100_000, 100_000).met


def _days(*values: int) -> tuple[Point, ...]:
    return tuple(Point(f"2026-12-{10 + i:02d}", value) for i, value in enumerate(values))


def test_body_progress_trend_raw_none() -> None:
    days, trend = _days(100_000, 99_000), (Point("2026-12-10", 100_000), Point("2026-12-11", 99_900))
    found = rules.body_progress(1, "at_most", 85_000, days, trend, "2026-12-16", trended=True)
    assert (found.current, found.basis, found.as_of) == (99_900, rules.TREND, "2026-12-11")
    assert found.gap == rules.Gap(14_900, False)
    assert found.latest == days[-1]
    one = rules.body_progress(1, "at_most", 85_000, _days(100_000), (), "2026-12-16", trended=True)
    assert (one.current, one.basis) == (100_000, rules.RAW)
    none = rules.body_progress(1, "at_most", 85_000, (), (), "2026-12-16", trended=True)
    assert (none.current, none.basis, none.gap) == (None, rules.NONE, None)


def test_girth_reads_the_last_daily_value() -> None:
    found = rules.body_progress(1, "at_most", 800, _days(900, 880), (), "2026-12-16", trended=False)
    assert (found.current, found.basis) == (880, rules.RAW)


def _set(reps: int, weight_g: int, day: str, kind: str = "work") -> LoggedSet:
    return LoggedSet(kind, reps=reps, weight_g=weight_g, local_date=day, set_id=1)


def test_e1rm_measured_wins_and_is_flagged() -> None:
    history = [_set(1, 95_000, "2026-11-03", "rm_test"), _set(5, 85_000, "2026-11-12")]
    from upkeep.domain.indicators import rm_test_measures

    rows = rm_table("epley", rm_test_measures(history), history)
    found = rules.e1rm_progress(1, 100_000, rows, None)
    assert (found.current, found.basis, found.as_of) == (95_000, rules.MEASURED, "2026-11-03")
    assert found.rm is not None and found.rm.flagged
    assert found.gap == rules.Gap(5_000, False)


def test_e1rm_estimate_only_and_without_rows() -> None:
    history = [_set(5, 85_000, "2026-11-12")]
    rows = rm_table("epley", [], history)
    found = rules.e1rm_progress(1, 100_000, rows, None)
    assert (found.current, found.basis) == (99_200, rules.ESTIMATED)
    estimate = best_estimate("epley", history)
    other = rules.e1rm_progress(1, 100_000, (), estimate)
    assert (other.current, other.basis) == (99_200, rules.ESTIMATED)
    assert rules.e1rm_progress(1, 100_000, (), None).basis == rules.NONE


def _run(distance_m: int, duration_s: int, day: str) -> LoggedSet:
    return LoggedSet("work", duration_s=duration_s, distance_m=distance_m, local_date=day)


def test_pace_and_distance_progress() -> None:
    sets = [_run(5_000, 1_500, "2026-11-01"), _run(10_000, 3_700, "2026-11-12")]
    pace = rules.pace_progress(1, 360, 10_000, sets)
    assert (pace.current, pace.basis, pace.as_of) == (370, rules.BEST_SET, "2026-11-12")
    assert pace.gap == rules.Gap(10, False)
    assert rules.pace_progress(1, 360, 10_000, sets[:1]).basis == rules.NONE
    distance = rules.distance_progress(1, 12_000, sets)
    assert (distance.current, distance.gap) == (10_000, rules.Gap(2_000, False))
    assert rules.distance_progress(1, 12_000, []).basis == rules.NONE


def _amounts(energy: int, *, partial: bool = False) -> Amounts:
    return Amounts({"energy": energy}, frozenset({"energy"}) if partial else frozenset())


def test_legacy_nutrition_goal() -> None:
    days = [_amounts(1_900), _amounts(2_100), _amounts(2_300), _amounts(0, partial=True)]
    found = rules.nutrition_goal_progress(1, "energy", "at_most", 2_000, days)
    assert (found.current, found.basis) == (2_100, rules.DAYS_AVERAGE)
    assert found.days == rules.NutritionDays(1, 3, 2_100)
    assert rules.nutrition_goal_progress(1, "energy", "at_most", 2_000, []).basis == rules.NONE


def _judge(role: str, target: int, eaten: int, state: str, *, partial: bool = False) -> Judgement:
    return Judgement("energy", role, target, eaten, state, abs(target - eaten), partial)


def test_on_target_per_role() -> None:
    assert rules.on_target(_judge("target", 2_000, 2_150, "exceeded")) is True
    assert rules.on_target(_judge("target", 2_000, 2_300, "exceeded")) is False
    assert rules.on_target(_judge("target", 2_000, 1_700, "remaining")) is False
    assert rules.on_target(_judge("cap", 50, 50, "under_cap")) is True
    assert rules.on_target(_judge("cap", 50, 60, "over_cap")) is False
    assert rules.on_target(_judge("minimum", 80, 80, "minimum_met")) is True
    assert rules.on_target(_judge("minimum", 80, 60, "below_minimum")) is False


def test_on_target_partial_only_when_certain() -> None:
    assert rules.on_target(_judge("target", 2_000, 2_000, "remaining", partial=True)) is None
    assert rules.on_target(_judge("target", 2_000, 2_500, "exceeded", partial=True)) is False
    assert rules.on_target(_judge("cap", 50, 40, "under_cap", partial=True)) is None
    assert rules.on_target(_judge("cap", 50, 60, "over_cap", partial=True)) is False
    assert rules.on_target(_judge("minimum", 80, 90, "minimum_met", partial=True)) is True
    assert rules.on_target(_judge("minimum", 80, 10, "below_minimum", partial=True)) is None


def test_adherence_counts_days_in_nutrient_order() -> None:
    sugars = Judgement("sugars", "cap", 50, 40, "under_cap", 10, False)
    over = Judgement("sugars", "cap", 50, 70, "over_cap", 20, False)
    day = [sugars, _judge("target", 2_000, 2_000, "remaining")]
    result = rules.adherence([day, [over, _judge("target", 2_000, 2_600, "exceeded")], [sugars]])
    assert result == (
        NutrientAdherence("energy", "target", 1, 2),
        NutrientAdherence("sugars", "cap", 2, 3),
    )
    assert rules.adherence([]) == ()
