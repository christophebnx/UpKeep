"""`domain.evolution` (P1, D-381 to D-383): the per-day series of an exercise."""

from __future__ import annotations

from upkeep.domain import evolution
from upkeep.domain.catalog import FieldKind, FieldParams
from upkeep.domain.evolution import SettingFact, chosen, evolution_series
from upkeep.domain.indicators import LoggedSet, Series
from upkeep.domain.sessions import SessionField

DAY_1, DAY_2 = "2026-11-01", "2026-11-03"


def lifted(
    set_id: int, day: str, reps: int | None, weight: int | None, kind: str = "work", session: int = 1
) -> LoggedSet:
    return LoggedSet(kind, reps, weight, session_id=session, local_date=day, set_id=set_id)


def variable(number: int, kind: str, scale: int | None = None) -> SessionField:
    return SessionField(f"var_{number}", FieldKind(kind, scale), FieldParams(), variable_id=number)


def values(series: tuple[Series, ...]) -> dict[str, list[tuple[str, int]]]:
    return {item.key: [(point.local_date, point.value) for point in item.points] for item in series}


SETS = [
    lifted(1, DAY_1, 10, 40000, "warmup"),
    lifted(2, DAY_1, 8, 60000),
    lifted(3, DAY_1, 1, 80000, "rm_test"),
    lifted(4, DAY_2, 6, 70000, session=2),
    lifted(5, DAY_2, None, 72500, session=3),
]


def test_core_series_in_order_count_work_and_rm_test_sets() -> None:
    found = evolution_series(SETS, {"reps", "weight"}, [], [], {}, [])

    assert [item.key for item in found] == ["sets", "total_reps", "best_reps", "top_load"]
    assert values(found) == {
        "sets": [(DAY_1, 2), (DAY_2, 2)],
        "total_reps": [(DAY_1, 9), (DAY_2, 6)],
        "best_reps": [(DAY_1, 8), (DAY_2, 6)],
        "top_load": [(DAY_1, 80000), (DAY_2, 72500)],
    }
    assert [item.unit_kind for item in found] == ["int", "int", "int", "weight"]


def test_a_quantity_the_exercise_lacks_or_never_logged_gives_no_series() -> None:
    found = evolution_series(SETS, {"weight", "distance"}, [], [], {}, [])

    assert [item.key for item in found] == ["sets", "top_load"]


def test_duration_and_distance_are_summed_per_day() -> None:
    runs = [
        LoggedSet("work", duration_s=600, distance_m=2000, local_date=DAY_1, set_id=1),
        LoggedSet("work", duration_s=900, distance_m=3200, local_date=DAY_1, set_id=2),
    ]

    found = values(evolution_series(runs, {"duration", "distance"}, [], [], {}, []))

    assert found["total_duration"] == [(DAY_1, 1500)]
    assert found["total_distance"] == [(DAY_1, 5200)]


def test_no_counted_set_no_series() -> None:
    assert evolution_series(SETS[:1], {"reps"}, [], [], {}, []) == ()


def test_set_variable_takes_the_day_maximum_of_counted_int_values() -> None:
    held = {1: {7: 99}, 2: {7: 12}, 3: {7: 16}, 4: {7: "text"}}

    found = evolution_series(SETS, set(), [variable(7, "weight")], [], held, [])

    assert values(found)["var_7"] == [(DAY_1, 16)]
    assert (found[-1].unit_kind, found[-1].variable_id) == ("weight", 7)


def test_setting_takes_the_last_row_of_the_day_among_sessions_with_counted_sets() -> None:
    facts = [
        SettingFact(1, DAY_1, 8, 3),
        SettingFact(2, DAY_2, 8, 4),
        SettingFact(3, DAY_2, 8, 6),
        SettingFact(3, DAY_2, 9, 75),
        SettingFact(4, DAY_2, 8, 9),
    ]

    found = evolution_series(SETS, set(), [], [variable(8, "int"), variable(9, "decimal", 1)], {}, facts)

    assert values(found)["var_8"] == [(DAY_1, 3), (DAY_2, 6)]
    assert values(found)["var_9"] == [(DAY_2, 75)]
    assert found[-1].scale == 1


def test_non_numeric_variables_are_left_out_and_measures_come_before_settings() -> None:
    held = {2: {1: "a", 2: 1, 3: 5}}
    facts = [SettingFact(1, DAY_1, 4, 2), SettingFact(1, DAY_1, 5, "a")]
    measures = [variable(1, "enum"), variable(2, "bool"), variable(3, "int")]
    settings = [variable(4, "int"), variable(5, "text")]

    found = evolution_series(SETS, set(), measures, settings, held, facts)

    assert [item.key for item in found] == ["sets", "var_3", "var_4"]


def test_chosen_falls_back_to_the_first_series() -> None:
    found = evolution_series(SETS, {"reps"}, [], [], {}, [])

    assert chosen(found, evolution.BEST_REPS) is found[2]
    assert chosen(found, "unknown") is found[0]
    assert chosen(found, None) is found[0]
    assert chosen((), "sets") is None
