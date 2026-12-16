"""Unit tests of `domain/forecast` (G1, D-181, D-182)."""

from datetime import date, timedelta
from fractions import Fraction

from upkeep.domain import forecast
from upkeep.domain.forecast import Rate, Reliability

TODAY = date(2026, 12, 16)


def _reliability(complete: int) -> Reliability:
    return Reliability(complete, 14, 7)


def test_reliability_counts_only_the_window() -> None:
    days = [TODAY - timedelta(days=offset) for offset in (0, 1, 13, 14, 20)]
    found = forecast.reliability(days, TODAY)
    assert (found.complete, found.window, found.minimum) == (3, 14, 7)
    assert not found.sufficient
    assert forecast.window(TODAY) == (date(2026, 12, 3), TODAY)


def test_rate_prefers_recent_with_enough_days() -> None:
    result = forecast.rate([-632] * 9, -532, _reliability(9))
    assert result == Rate(Fraction(-632), forecast.RECENT, 9, True)


def test_rate_falls_back_to_the_plan_unreliable() -> None:
    result = forecast.rate([-600] * 3, -532, _reliability(3))
    assert result == Rate(Fraction(-532), forecast.PLAN, 0, False)
    assert forecast.rate([], None, _reliability(0)) is None


def test_eta_from_the_plan_and_from_recent_days() -> None:
    plan = forecast.eta(
        100_000, 85_000, "at_most", Rate(Fraction(-532), forecast.PLAN, 0, False), TODAY, None
    )
    assert plan.state == forecast.RANGE
    assert plan.kcal_needed == 115_500
    assert (plan.days_min, plan.days_max) == (174, 290)
    assert plan.earliest == TODAY + timedelta(days=174)
    recent = forecast.eta(
        100_000, 85_000, "at_most", Rate(Fraction(-632), forecast.RECENT, 9, True), TODAY, None
    )
    assert (recent.days_min, recent.days_max) == (147, 244)


def test_eta_states() -> None:
    deficit = Rate(Fraction(-500), forecast.PLAN, 0, False)
    assert forecast.eta(None, 85_000, "at_most", deficit, TODAY, None).state == forecast.NO_VALUE
    assert forecast.eta(84_000, 85_000, "at_most", deficit, TODAY, None).state == forecast.REACHED
    assert forecast.eta(100_000, 85_000, "at_most", None, TODAY, None).state == forecast.NO_RATE
    surplus = Rate(Fraction(200), forecast.PLAN, 0, False)
    assert forecast.eta(100_000, 85_000, "at_most", surplus, TODAY, None).state == forecast.WRONG_WAY
    zero = Rate(Fraction(0), forecast.PLAN, 0, False)
    assert forecast.eta(100_000, 85_000, "at_most", zero, TODAY, None).state == forecast.WRONG_WAY
    slow = Rate(Fraction(-100), forecast.PLAN, 0, False)
    assert forecast.eta(100_000, 85_000, "at_most", slow, TODAY, None).state == forecast.TOO_FAR


def test_gain_goal_with_a_surplus() -> None:
    result = forecast.eta(
        70_000, 75_000, "at_least", Rate(Fraction(300), forecast.PLAN, 0, False), TODAY, None
    )
    assert result.state == forecast.RANGE
    assert result.remaining_g == 5_000


def test_deadline_balance_only_when_the_latest_date_is_after_it() -> None:
    rate = Rate(Fraction(-532), forecast.PLAN, 0, False)
    late = forecast.eta(100_000, 85_000, "at_most", rate, TODAY, TODAY + timedelta(days=200))
    assert late.deadline_kcal_per_day == -578
    early = forecast.eta(100_000, 85_000, "at_most", rate, TODAY, TODAY + timedelta(days=400))
    assert early.deadline_kcal_per_day is None
    past = forecast.eta(100_000, 85_000, "at_most", rate, TODAY, TODAY - timedelta(days=1))
    assert past.deadline_kcal_per_day is None


def test_rate_and_weeks_are_rounded_by_the_domain() -> None:
    assert Rate(Fraction(-1063, 2), forecast.RECENT, 9, True).rounded_kcal_per_day == -531
    assert Rate(Fraction(-1065, 2), forecast.RECENT, 9, True).rounded_kcal_per_day == -532
    found = forecast.Eta(forecast.RANGE, 0, 0, None, 8, 15, None, None, None)
    assert (found.weeks_min, found.weeks_max) == (2, 3)
    assert forecast.Eta(forecast.REACHED, 0, 0, None, None, None, None, None, None).weeks_min is None
