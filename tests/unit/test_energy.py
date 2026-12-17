"""Energy rules (E1): setting, basal, durations, session and day kcal, override, balance."""

from __future__ import annotations

from datetime import date
from fractions import Fraction

import pytest

from upkeep.domain import energy
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.energy import (
    BodyState,
    EnergySetting,
    ExerciseFacts,
    SessionFacts,
)
from upkeep.domain.profile import Profile
from upkeep.domain.vocabulary import EXERCISE_CATEGORIES

DAY = date(2026, 12, 16)
PROFILE = Profile(1800, date(1979, 6, 1), "male", None)
KATCH = BodyState(100_000, "2026-12-15", 310, "2026-12-10")
MIFFLIN = BodyState(100_000, "2026-12-15")
START = "2026-12-16T10:00:00Z"
RUN = ExerciseFacts(1, "Course", "cardio", EnergySetting("per_km"), 1, 3600, 8000)


def _session(
    *exercises: ExerciseFacts,
    ended_at: str | None = "2026-12-16T11:00:00Z",
    last_set_at: str | None = None,
    measured_kcal: int | None = None,
    source: str | None = None,
) -> SessionFacts:
    return SessionFacts(
        id=1,
        local_date="2026-12-16",
        started_at=START,
        ended_at=ended_at,
        last_set_at=last_set_at,
        measured_kcal=measured_kcal,
        source=source,
        exercises=exercises,
    )


def _strength(exercise_id: int, sets: int) -> ExerciseFacts:
    return ExerciseFacts(exercise_id, f"E{exercise_id}", "strength", energy.DEFAULT, sets, 0, 0)


def _basal() -> energy.Basal:
    found = energy.basal(KATCH, PROFILE, DAY)
    assert found is not None
    return found


def test_category_defaults_cover_every_category() -> None:
    assert set(energy.CATEGORY_DEFAULT_MET_TENTHS) == set(EXERCISE_CATEGORIES)


def test_setting_draft_and_effective() -> None:
    problems: list[Problem] = []
    assert energy.energy_setting_draft(problems, "", "") == energy.DEFAULT
    assert energy.energy_setting_draft(problems, "met", "8") == EnergySetting("met", 80)
    assert not problems
    energy.energy_setting_draft(problems, "bogus", "0,5")
    energy.energy_setting_draft(problems, None, "8,25")
    assert [(p.field, p.code) for p in problems] == [
        ("energy_method", "invalid_choice"),
        ("met", "met_range"),
        ("met", "too_many_decimals"),
    ]
    assert energy.effective(energy.DEFAULT, "cardio") == ("met", 70)
    assert energy.effective(EnergySetting(None, 90), "strength") == ("met", 90)
    assert energy.effective(EnergySetting("per_km", 90), "cardio") == ("per_km", None)
    assert energy.effective(EnergySetting("none"), "strength") == ("none", None)


def test_katch_mcardle_at_100_kg_and_31_percent() -> None:
    found = _basal()
    assert (found.formula, found.lean_g, found.kcal) == (energy.KATCH_MCARDLE, 69_000, 1860)
    assert found.kcal_exact == Fraction(18604, 10)


def test_mifflin_st_jeor_without_body_fat() -> None:
    found = energy.basal(MIFFLIN, PROFILE, DAY)
    assert found is not None and (found.formula, found.kcal) == (energy.MIFFLIN_ST_JEOR, 1895)
    woman = energy.basal(MIFFLIN, Profile(1800, date(1979, 6, 1), "female"), DAY)
    assert woman is not None and woman.kcal == 1729


def test_no_basal_and_what_is_missing() -> None:
    assert energy.basal(BodyState(), PROFILE, DAY) is None
    assert energy.basal(MIFFLIN, Profile(), DAY) is None
    assert energy.missing_for_basal(MIFFLIN, Profile(sex="male")) == ("height", "birth_date")
    assert energy.missing_for_basal(BodyState(), PROFILE) == ("weight",)
    assert energy.missing_for_basal(KATCH, Profile()) == ()


def test_a_run_of_one_hour_8_km_at_100_kg() -> None:
    result = energy.session_energy(_session(RUN), 100_000, _basal(), 120)
    assert (result.origin, result.gross, result.resting, result.net) == ("estimated", 800, 93, 707)
    assert result.missing == ()


def test_a_measured_value_replaces_the_estimate() -> None:
    result = energy.session_energy(_session(RUN, measured_kcal=650, source="device"), 100_000, _basal(), 120)
    assert (result.origin, result.gross, result.net, result.source) == ("measured", 650, 557, "device")
    assert result.exercises[0].gross_exact == 800
    unknown = energy.session_energy(_session(RUN, measured_kcal=650), 100_000, _basal(), 120)
    assert (unknown.origin, unknown.source) == ("measured", None)


def test_without_a_basal_an_estimate_has_no_net_and_a_measure_counts_in_full() -> None:
    estimate = energy.session_energy(_session(RUN), 100_000, None, 120)
    assert (estimate.gross, estimate.net, estimate.missing) == (800, None, ("basal",))
    measured = energy.session_energy(_session(RUN, measured_kcal=650, source="device"), 100_000, None, 120)
    assert (measured.net, measured.missing) == (650, ("basal",))


def test_no_weight_and_no_distance_and_none_method() -> None:
    no_weight = energy.session_energy(_session(RUN), None, None, 120)
    assert (no_weight.gross, no_weight.net, no_weight.missing) == (None, None, ("weight",))
    no_distance = ExerciseFacts(1, "Course", "cardio", EnergySetting("per_km"), 1, 3600, 0)
    result = energy.session_energy(_session(no_distance), 100_000, _basal(), 120)
    assert (result.gross, result.missing) == (0, ("distance",))
    stretch = ExerciseFacts(2, "Stretch", "strength", EnergySetting("none"), 3, 0, 0)
    assert energy.session_energy(_session(stretch), 100_000, _basal(), 120).gross == 0


def test_met_of_an_untimed_strength_session() -> None:
    result = energy.session_energy(_session(_strength(1, 5)), 100_000, _basal(), 120)
    assert (result.gross, result.net) == (350, 257)


def test_net_is_clamped_at_zero() -> None:
    slow = _session(_strength(1, 1), measured_kcal=50)
    assert energy.session_energy(slow, 100_000, _basal(), 120).net == 0


def test_a_measured_session_without_sets_rests_over_its_wall_time() -> None:
    result = energy.session_energy(_session(measured_kcal=650, source="device"), 100_000, _basal(), 120)
    assert (result.duration_s, result.resting, result.net) == (3600, 93, 557)
    long = _session(measured_kcal=650, ended_at="2026-12-16T18:00:00Z")
    assert energy.session_energy(long, 100_000, _basal(), 120).duration_s == energy.MAX_SESSION_S


def test_durations() -> None:
    assert energy.durations(_session(RUN)) == {1: 3600}
    shared = energy.durations(_session(_strength(1, 4), _strength(2, 2)))
    assert shared == {1: 2400, 2: 1200}
    mixed = ExerciseFacts(3, "Row", "cardio", energy.DEFAULT, 1, 1800, 0)
    both = _session(mixed, _strength(1, 1), ended_at="2026-12-16T12:00:00Z")
    assert energy.durations(both) == {3: 1800, 1: 5400}
    assert energy.durations(_session(_strength(1, 2), ended_at=START)) == {1: 360}
    capped = _session(_strength(1, 1), ended_at="2026-12-16T18:00:00Z")
    assert energy.durations(capped) == {1: energy.MAX_SESSION_S}
    open_one = _session(_strength(1, 1), ended_at=None, last_set_at="2026-12-16T10:30:00Z")
    assert energy.durations(open_one) == {1: 1800}
    assert energy.durations(_session()) == {}


def test_net_is_rounded_once_per_day() -> None:
    # 0,5 kcal net exact each (1 kcal gross, no basal deduction at 0 s): the day shows 1, not 0 + 0
    half = Fraction(1, 2)
    assert energy.round_kcal(half) == 1
    assert energy.round_kcal(half + half) == 1 and energy.round_kcal(Fraction(499, 1000)) == 0


def test_training_day_target_exceeds_a_rest_day_by_the_net_exercise() -> None:
    rest = energy.day_energy(DAY, KATCH, PROFILE, [], 2200)
    trained = energy.day_energy(DAY, KATCH, PROFILE, [_session(RUN)], 2200)
    assert (rest.target, rest.expenditure, rest.sedentary) == (2200, 2232, 2232)
    assert (trained.target, trained.expenditure, trained.exercise_net) == (2907, 2939, 707)
    assert trained.target - rest.target == trained.exercise_net


def test_day_without_plan_or_weight() -> None:
    assert energy.day_energy(DAY, KATCH, PROFILE, [], None).target is None
    day = energy.day_energy(DAY, BodyState(), Profile(), [_session(RUN)], 2200)
    assert (day.target, day.expenditure, day.missing[0]) == (2200, None, "weight")


def test_balance() -> None:
    assert energy.balance(1850, 2939) == -1089
    assert energy.balance(1850, None) is None


def test_measured_range_error_bounds_are_grouped() -> None:
    with pytest.raises(CatalogError) as error:
        energy.measured_draft("6000", "manual")
    params = error.value.problems[0].params
    assert params["max"] == "5\u202f000" and params["min"] == "1"


def test_measured_draft() -> None:
    assert energy.measured_draft("", "device").kcal is None
    draft = energy.measured_draft("650", "device")
    assert (draft.kcal, draft.provenance.source) == (650, "device")
    assert energy.measured_draft("650", None).provenance.source is None
    for raw, code in (("0", "out_of_range_energy"), ("6000", "out_of_range_energy"), ("abc", "not_a_number")):
        with pytest.raises(CatalogError) as error:
            energy.measured_draft(raw, "manual")
        assert error.value.problems[0].code == code
    with pytest.raises(CatalogError) as error:
        energy.measured_draft("650", "ciqual")
    assert error.value.problems[0].field == "source"


# --- reference values of the formulas and small helpers --------------------------------------------


def test_katch_mcardle_reference_values() -> None:
    assert energy.katch_mcardle(60_000) == Fraction(1666)
    assert energy.katch_mcardle(0) == Fraction(370)
    assert energy.katch_mcardle(60_500) == Fraction(370) + Fraction(216, 10) * Fraction(121, 2)


def test_mifflin_st_jeor_reference_values() -> None:
    assert energy.mifflin_st_jeor(80_000, 1800, 40, "male") == Fraction(1730)
    assert energy.mifflin_st_jeor(80_000, 1800, 40, "female") == Fraction(1564)
    assert energy.mifflin_st_jeor(80_500, 1805, 40, "male") == Fraction(13905, 8)


def test_resting_per_s_is_basal_times_factor_per_second() -> None:
    basal = energy.Basal(energy.KATCH_MCARDLE, Fraction(1728), None, {})
    assert energy.resting_per_s(basal, 120) == Fraction(3, 125)
    assert energy.resting_per_s(basal, 100) * energy.SECONDS_PER_DAY == 1728
    assert energy.resting_per_s(basal, 0) == 0


def test_wall_seconds_closed_open_and_missing_end() -> None:
    assert energy.wall_seconds(_session(_strength(1, 3))) == 3600
    open_session = _session(_strength(1, 3), ended_at=None, last_set_at="2026-12-16T10:30:00Z")
    assert energy.wall_seconds(open_session) == 1800
    assert energy.wall_seconds(_session(_strength(1, 3), ended_at=None)) == 0


def test_wall_seconds_prefers_the_end_and_is_capped_and_never_negative() -> None:
    both = _session(_strength(1, 3), last_set_at="2026-12-16T10:10:00Z")
    assert energy.wall_seconds(both) == 3600
    long = _session(_strength(1, 3), ended_at="2026-12-16T15:00:00Z")
    assert energy.wall_seconds(long) == energy.MAX_SESSION_S == 10_800
    exact = _session(_strength(1, 3), ended_at="2026-12-16T13:00:00Z")
    assert energy.wall_seconds(exact) == energy.MAX_SESSION_S
    before = _session(_strength(1, 3), ended_at="2026-12-16T09:00:00Z")
    assert energy.wall_seconds(before) == 0


def test_exercise_gross_per_km_is_kg_times_km() -> None:
    result = energy.exercise_gross(RUN, 3600, 80_000)
    assert (result.method, result.met_tenths, result.gross_exact, result.missing) == (
        "per_km",
        None,
        640,
        None,
    )
    assert (result.duration_s, result.distance_m, result.weight_g) == (3600, 8000, 80_000)


def test_exercise_gross_met_is_met_times_kg_times_hours() -> None:
    facts = ExerciseFacts(2, "Rameur", "cardio", EnergySetting("met", 80), 1, 1800, 0)
    result = energy.exercise_gross(facts, 1800, 70_000)
    assert (result.method, result.met_tenths, result.gross_exact) == ("met", 80, 280)
    default = energy.exercise_gross(_strength(3, 3), 3600, 70_000)
    assert default.met_tenths == 35 and default.gross_exact == Fraction(35, 10) * 70


def test_exercise_gross_none_is_zero_even_without_weight() -> None:
    facts = ExerciseFacts(4, "Marche", "cardio", EnergySetting("none"), 1, 600, 0)
    for weight in (None, 70_000):
        result = energy.exercise_gross(facts, 600, weight)
        assert (result.gross_exact, result.missing) == (0, None)


def test_exercise_gross_unknown_without_weight_or_distance() -> None:
    no_weight = energy.exercise_gross(RUN, 3600, None)
    assert (no_weight.gross_exact, no_weight.missing) == (None, "weight")
    no_weight_met = energy.exercise_gross(_strength(5, 2), 600, None)
    assert (no_weight_met.gross_exact, no_weight_met.missing) == (None, "weight")
    no_distance = ExerciseFacts(1, "Course", "cardio", EnergySetting("per_km"), 1, 3600, 0)
    result = energy.exercise_gross(no_distance, 3600, 80_000)
    assert (result.gross_exact, result.missing) == (None, "distance")


@pytest.mark.parametrize(
    ("tenths", "text"),
    [(80, "8,0"), (35, "3,5"), (10, "1,0"), (200, "20,0"), (5, "0,5"), (75, "7,5")],
)
def test_met_text_keeps_one_decimal(tenths: int, text: str) -> None:
    assert energy.met_text(tenths) == text
