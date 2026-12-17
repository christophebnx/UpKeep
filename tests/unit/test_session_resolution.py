"""Resolution of a dictated session into a draft (A2b, D-209, D-210): every mapping rule, pure."""

from __future__ import annotations

from datetime import date, datetime, time

import pytest

from upkeep.domain import session_resolution as rules
from upkeep.domain.catalog import CatalogError, FieldKind, FieldParams, core_kind
from upkeep.domain.session_dictation import (
    CatalogExercise,
    CatalogVariable,
    DictatedExercise,
    DictatedSet,
    DictatedValue,
    SessionDictation,
    UnmatchedItem,
)
from upkeep.domain.sessions import SessionField, variable_field

NOW = datetime(2026, 12, 17, 19, 40)  # recording time, local naive (a Thursday)
PARAMS = FieldParams()


def core(*quantities: str) -> tuple[SessionField, ...]:
    return tuple(SessionField(q, core_kind(q), PARAMS, core_quantity=q) for q in quantities)


def variable(
    code: str, vid: int, kind: FieldKind, scope: str = "set", values: tuple[object, ...] = ()
) -> CatalogVariable:
    field = SessionField(variable_field(vid), kind, PARAMS, variable_id=vid)
    return CatalogVariable(code, code.upper(), kind.kind, kind.scale, scope, None, values, field)  # type: ignore[arg-type]


RPE = variable("rpe", 1, FieldKind("decimal", 1))
RESISTANCE = variable("resistance", 2, FieldKind("int"), "setting")
GRIP = variable("grip", 3, FieldKind("enum", None, ("wide", "narrow")))
BELT = variable("belt", 4, FieldKind("bool"))
TAG = variable("tag", 5, FieldKind("text"))

BENCH = CatalogExercise(1, "Bench", (), "strength", core("reps", "weight"), (RPE, GRIP, BELT, TAG))
ROWER = CatalogExercise(2, "Rower", (), "cardio", core("duration", "distance"), (RESISTANCE,))
PULLUP = CatalogExercise(3, "Pull-up", (), "bodyweight", core("reps"), ())
CATALOG = [BENCH, ROWER, PULLUP]


def dset(
    reps: int | None = None,
    weight: int | None = None,
    kind: str | None = "work",
    duration: int | None = None,
    distance: int | None = None,
    **measures: object,
) -> DictatedSet:
    return DictatedSet(
        type=kind,  # type: ignore[arg-type]
        reps=reps,
        weight_g=weight,
        duration_s=duration,
        distance_m=distance,
        measures=[DictatedValue(key=k, value=v) for k, v in measures.items()],  # type: ignore[arg-type]
    )


def item(
    key: str, sets: list[DictatedSet], order: int = 0, settings: dict[str, object] | None = None
) -> DictatedExercise:
    return DictatedExercise(
        order=order,
        exercise=key,
        said="said",
        settings=[DictatedValue(key=k, value=v) for k, v in (settings or {}).items()],  # type: ignore[arg-type]
        sets=sets,
        notes=None,
    )


def dictation(
    exercises: list[DictatedExercise] | None = None,
    unmatched: list[UnmatchedItem] | None = None,
    **session: object,
) -> SessionDictation:
    base: dict[str, object] = {
        "date": None, "start_time": None, "duration_s": None, "location": None, "notes": None,
    }  # fmt: skip
    return SessionDictation(exercises=exercises or [], unmatched=unmatched or [], **{**base, **session})  # type: ignore[arg-type]


def draft(dic: SessionDictation, choices: dict[str, rules.RowChoice] | None = None) -> rules.ResolvedDraft:
    return rules.resolve(dic, CATALOG, NOW, None, choices)


def only_row(*sets: DictatedSet, key: str = "e1", **kw: object) -> rules.ResolvedRow:
    (row,) = draft(dictation([item(key, list(sets), **kw)])).rows  # type: ignore[arg-type]
    return row


def codes(reasons: tuple[rules.Reason, ...]) -> list[str]:
    return [r.code for r in reasons]


# --- values: canonical units back to the input texts


def test_a_clean_row_is_ok_with_kilograms_and_scaled_decimals_as_texts() -> None:
    row = only_row(dset(8, 70_500, rpe=85))
    assert (row.state, row.reasons, row.include) == ("ok", (), True)
    (one,) = row.sets
    assert one.texts == {"reps": "8", "weight": "70,5", "var_1": "8,5"}
    assert (one.type, one.include, one.reasons, one.key, one.number) == ("work", True, (), "0.0", 1)
    assert row.committed and row.kept_sets == (one,)


def test_durations_and_distances_use_their_input_texts() -> None:
    row = only_row(dset(duration=300, distance=1500), key="e2", settings={"resistance": 6})
    (one,) = row.sets
    assert one.texts["duration"] == "5:00" and one.texts["distance"] == "1,5"
    assert row.settings == {"var_2": "6"}


def test_enum_keys_booleans_and_text_are_kept_as_stored_texts() -> None:
    row = only_row(dset(5, 60_000, grip="wide", belt=True, tag="paused"))
    assert row.sets[0].texts["var_3"] == "wide"
    assert row.sets[0].texts["var_4"] == "1"
    assert row.sets[0].texts["var_5"] == "paused"
    assert row.state == "ok"


def test_a_false_boolean_is_stored_as_zero() -> None:
    assert only_row(dset(5, 60_000, belt=False)).sets[0].texts["var_4"] == "0"


@pytest.mark.parametrize(
    ("measures", "key"),
    [
        ({"grip": "oblique"}, "grip"),  # an enum key the variable does not have
        ({"grip": 3}, "grip"),  # a number for an enum
        ({"belt": 1}, "belt"),  # an integer is not a boolean
        ({"rpe": True}, "rpe"),  # a boolean is not a number
        ({"rpe": "hard"}, "rpe"),
        ({"tag": 4}, "tag"),
        ({"cadence": 90}, "cadence"),  # a key the exercise does not link
        ({"resistance": 6}, "resistance"),  # a setting named in a set of an exercise without it
    ],
)
def test_a_value_that_fits_nowhere_is_dropped_with_a_visible_reason(
    measures: dict[str, object], key: str
) -> None:
    row = only_row(dset(5, 60_000, **measures))
    (one,) = row.sets
    assert one.texts == {"reps": "5", "weight": "60"}
    assert [(r.code, r.params["key"]) for r in one.reasons] == [("dropped_value", key)]
    assert row.state == "check" and one.flagged


def test_a_setting_dictated_inside_a_set_goes_to_the_row_settings() -> None:
    row = only_row(dset(duration=300, resistance=7), key="e2")
    assert row.settings == {"var_2": "7"} and row.sets[0].texts == {"duration": "5:00"}


def test_a_setting_listed_in_the_settings_is_read_and_a_set_variable_there_is_dropped() -> None:
    row = only_row(dset(duration=60), key="e2", settings={"resistance": 4, "cadence": 9})
    assert row.settings == {"var_2": "4"}
    assert [(r.code, r.params["key"]) for r in row.reasons] == [("dropped_value", "cadence")]
    wrong = only_row(dset(5, 60_000), settings={"rpe": 85})  # a set-scope variable given as a setting
    assert wrong.settings == {} and [r.params["key"] for r in wrong.reasons] == ["rpe"]


def test_a_core_quantity_the_exercise_does_not_record_is_dropped() -> None:
    row = only_row(dset(6, 20_000), key="e3")  # pull-ups record reps only
    assert row.sets[0].texts == {"reps": "6"}
    assert [(r.code, r.params["value"]) for r in row.sets[0].reasons] == [("dropped_value", "20000")]


# --- plausibility: flagged, value kept


@pytest.mark.parametrize(
    ("kwargs", "key", "code", "text"),
    [
        ({"reps": 0}, "e1", "reps_implausible", "0"),
        ({"reps": 201}, "e1", "reps_implausible", "201"),
        ({"reps": 5, "weight": 600_000}, "e1", "weight_implausible", "600"),
        ({"reps": 5, "weight": 80}, "e1", "unit_suspect", "0,08"),  # said « 80 » meaning kilograms
        ({"reps": 5, "weight": 999}, "e1", "unit_suspect", "0,999"),
        ({"duration": 3}, "e2", "duration_implausible", "0:03"),
        ({"duration": 6 * 3600 + 1}, "e2", "duration_implausible", "6:00:01"),
        ({"distance": 5}, "e2", "distance_implausible", "5 m"),
    ],
)
def test_an_implausible_value_is_flagged_and_kept(
    kwargs: dict[str, int], key: str, code: str, text: str
) -> None:
    row = only_row(dset(**kwargs), key=key)
    (one,) = row.sets
    assert codes(one.reasons) == [code] and row.state == "check" and one.include
    assert text in one.texts.values()


@pytest.mark.parametrize("value", [1000, 500_000])
def test_the_weight_bounds_are_inclusive(value: int) -> None:
    assert only_row(dset(5, value)).sets[0].reasons == ()


@pytest.mark.parametrize(
    ("kwargs", "key"),
    [
        ({"reps": 1}, "e1"),
        ({"reps": 200}, "e1"),
        ({"duration": 5}, "e2"),
        ({"duration": 6 * 3600}, "e2"),
        ({"distance": 10}, "e2"),
        ({"distance": 200_000}, "e2"),
    ],
)
def test_the_other_bounds_are_inclusive(kwargs: dict[str, int], key: str) -> None:
    assert only_row(dset(**kwargs), key=key).sets[0].reasons == ()


def test_the_low_weight_bound_is_inclusive_outside_the_unit_suspect_categories() -> None:
    band = CatalogExercise(9, "Band", (), "bodyweight", core("reps", "weight"), ())
    for value, expected in ((500, []), (499, ["weight_implausible"])):
        row = rules.resolve(dictation([item("e9", [dset(weight=value)])]), [band], NOW, None).rows[0]
        assert codes(row.sets[0].reasons) == expected


def test_a_small_weight_is_not_a_unit_suspect_outside_strength_and_kettlebell() -> None:
    row = rules.resolve(
        dictation([item("e9", [dset(weight=400)])]),
        [CatalogExercise(9, "Band", (), "bodyweight", core("reps", "weight"), ())],
        NOW,
        None,
    ).rows[0]
    assert codes(row.sets[0].reasons) == ["weight_implausible"]


def test_a_kettlebell_weight_under_a_kilogram_is_a_unit_suspect() -> None:
    bell = CatalogExercise(9, "Swing", (), "kettlebell", core("reps", "weight"), ())
    row = rules.resolve(dictation([item("e9", [dset(15, 24)])]), [bell], NOW, None).rows[0]
    assert codes(row.sets[0].reasons) == ["unit_suspect"]


def test_a_variable_value_above_the_storable_maximum_is_flagged() -> None:
    row = only_row(dset(5, 60_000, rpe=10**12))
    assert [(r.code, r.params) for r in row.sets[0].reasons] == [
        (
            "value_implausible",
            {"key": "rpe", "label": "RPE", "value": str(10**12), "kind": "decimal", "scale": "1"},
        )
    ]


# --- sets and types


def test_a_set_without_any_value_is_flagged_empty_and_unchecked() -> None:
    row = only_row(dset(), dset(5, 60_000))
    assert codes(row.sets[0].reasons) == ["empty_set"] and not row.sets[0].include
    assert row.sets[1].include and len(row.kept_sets) == 1


def test_a_missing_type_is_work_and_a_type_the_exercise_lacks_is_changed_with_a_flag() -> None:
    row = only_row(
        dset(5, 60_000, kind=None), dset(5, 60_000, kind="warmup"), dset(1, 100_000, kind="rm_test")
    )
    assert [s.type for s in row.sets] == ["work", "warmup", "rm_test"] and row.state == "ok"
    pull = only_row(dset(5, kind="rm_test"), key="e3")
    assert pull.sets[0].type == "work" and codes(pull.sets[0].reasons) == ["type_changed"]


def test_an_item_without_sets_is_checked_but_commits_nothing() -> None:
    row = only_row()
    assert codes(row.reasons) == ["no_sets"] and row.state == "check" and not row.committed


def test_more_than_thirty_sets_is_flagged() -> None:
    row = only_row(*[dset(5, 60_000)] * (rules.MANY_SETS + 1))
    assert codes(row.reasons) == ["many_sets"]
    assert codes(only_row(*[dset(5, 60_000)] * rules.MANY_SETS).reasons) == []


# --- rows: exercise, unmatched, order


def test_an_unknown_exercise_key_is_unresolved_and_keeps_what_was_said() -> None:
    (row,) = draft(dictation([item("e999", [dset(5, 60_000)])])).rows
    assert (row.state, row.exercise, row.sets) == ("unresolved", None, ())
    assert codes(row.reasons) == ["unknown_exercise"] and not row.committed
    assert row.dictated[0].reps == 5 and row.dictated[0].weight_g == 60_000


def test_an_unmatched_item_is_unresolved_with_its_core_values() -> None:
    unmatched = UnmatchedItem(order=0, said="leg press", sets=[dset(12, 120_000)] * 3)
    (row,) = draft(dictation(unmatched=[unmatched])).rows
    assert (row.state, row.said, len(row.dictated)) == ("unresolved", "leg press", 3)
    assert codes(row.reasons) == ["no_exercise"]


def test_the_page_pick_resolves_an_unmatched_row_and_overrides_a_matched_one() -> None:
    unmatched = UnmatchedItem(order=0, said="leg press", sets=[])
    # no dictated sets to resolve: the picked exercise just replaces the row's exercise
    picked = draft(dictation(unmatched=[unmatched]), {"0": rules.RowChoice(exercise_id=1)}).rows[0]
    assert picked.exercise is BENCH and "picked" in codes(picked.reasons)
    over = draft(dictation([item("e1", [dset(5, 60_000)])]), {"0": rules.RowChoice(exercise_id=2)}).rows[0]
    assert over.exercise is ROWER
    stale = draft(dictation([item("e1", [dset(5, 60_000)])]), {"0": rules.RowChoice(exercise_id=77)}).rows[0]
    assert stale.exercise is BENCH  # an id outside the catalog is ignored


def test_rows_follow_the_report_order_and_an_exercise_precedes_an_unmatched_on_a_tie() -> None:
    dic = dictation(
        [item("e1", [dset(5, 60_000)], order=2), item("e3", [dset(5)], order=1)],
        [UnmatchedItem(order=1, said="odd", sets=[]), UnmatchedItem(order=0, said="first", sets=[])],
    )
    rows = draft(dic).rows
    assert [(r.key, r.said) for r in rows] == [("0", "first"), ("1", "said"), ("2", "odd"), ("3", "said")]


def test_an_archived_or_removed_exercise_is_unknown() -> None:
    rows = rules.resolve(dictation([item("e1", [dset(5, 60_000)])]), [ROWER], NOW, None).rows
    assert codes(rows[0].reasons) == ["unknown_exercise"]


# --- the include model


def test_a_row_unchecked_by_the_page_commits_nothing_and_a_set_is_kept_only_if_both_are_checked() -> None:
    dic = dictation([item("e1", [dset(5, 60_000), dset(5, 62_500)])])
    off = draft(dic, {"0": rules.RowChoice(include=False)}).rows[0]
    assert not off.include and off.kept_sets == () and not off.committed
    one = draft(
        dic,
        {
            "0": rules.RowChoice(
                include=True,
                sets={
                    0: rules.SetChoice(include=False, texts={"reps": "5"}),
                    1: rules.SetChoice(include=True, type="warmup", texts={"reps": "6", "weight": "62.5"}),
                },
            )
        },
    ).rows[0]
    assert [s.include for s in one.sets] == [False, True]
    assert one.sets[1].type == "warmup" and one.sets[1].texts == {"reps": "6", "weight": "62.5"}
    assert [s.key for s in one.kept_sets] == ["0.1"]


def test_a_set_checkbox_not_sent_means_unchecked_and_an_unknown_type_keeps_the_dictated_one() -> None:
    dic = dictation([item("e1", [dset(5, 60_000, kind="warmup")])])
    row = draft(
        dic, {"0": rules.RowChoice(sets={0: rules.SetChoice(type="bogus", texts={"reps": "5"})})}
    ).rows[0]
    assert not row.sets[0].include and row.sets[0].type == "warmup"


def test_the_row_settings_typed_in_the_page_replace_the_dictated_ones() -> None:
    dic = dictation([item("e2", [dset(duration=60)], settings={"resistance": 3})])
    row = draft(dic, {"0": rules.RowChoice(settings={"var_2": "8", "var_9": ""})}).rows[0]
    assert row.settings == {"var_2": "8"}


def test_the_counts_of_the_draft_cover_only_what_would_be_committed() -> None:
    dic = dictation(
        [item("e1", [dset(5, 60_000)] * 2), item("e3", [dset()], order=1)],
        [UnmatchedItem(order=2, said="x", sets=[dset(3)])],
    )
    result = draft(dic)
    assert (result.exercise_count, result.set_count) == (1, 2)


# --- the session fields and the defaults of D-210


@pytest.mark.parametrize(
    ("said", "expected", "defaults"),
    [
        # nothing said: the recording day, the recording time (a day's session ends now)
        ({}, ("2026-12-17", "19:40", ""), ["date", "start", "duration", "location"]),
        # a duration alone: the start is the recording time minus the duration
        ({"duration_s": 4200}, ("2026-12-17", "18:30", "70"), ["date", "start", "location"]),
        ({"date": "2026-12-17", "start_time": "18:00", "duration_s": 4200, "location": "home"},
         ("2026-12-17", "18:00", "70"), []),
        # another day, no start said: noon
        ({"date": "2026-12-15"}, ("2026-12-15", "12:00", ""), ["start", "duration", "location"]),
        # a future day is ignored for the recording day
        ({"date": "2026-12-20", "start_time": "07:00"}, ("2026-12-17", "07:00", ""),
         ["date_ignored", "duration", "location"]),
    ],
)  # fmt: skip
def test_the_session_fields_and_the_defaults_used(
    said: dict[str, object], expected: tuple[str, str, str], defaults: list[str]
) -> None:
    result = rules.resolve_session(dictation(**said), NOW, None)
    assert (result.local_date, result.start_time, result.duration_min) == expected
    assert list(result.defaults) == defaults


def test_a_duration_longer_than_the_day_so_far_starts_at_midnight() -> None:
    early = datetime(2026, 12, 17, 0, 30)
    times = rules.session_times(dictation(duration_s=7200), early)
    assert times.start == datetime(2026, 12, 17, 0, 0) and times.end == datetime(2026, 12, 17, 2, 0)


def test_the_end_is_the_start_plus_the_duration_and_the_start_when_none() -> None:
    times = rules.session_times(dictation(start_time="18:00", duration_s=3600, date="2026-12-16"), NOW)
    assert (times.start, times.end) == (datetime(2026, 12, 16, 18, 0), datetime(2026, 12, 16, 19, 0))
    alone = rules.session_times(dictation(start_time="18:00"), NOW)
    assert alone.start == alone.end


def test_the_duration_in_minutes_rounds_half_up() -> None:
    assert rules.resolve_session(dictation(duration_s=90), NOW, None).duration_min == "2"
    assert rules.resolve_session(dictation(duration_s=89), NOW, None).duration_min == "1"


def test_the_location_defaults_to_the_last_session_then_the_gym_and_notes_are_kept() -> None:
    assert rules.resolve_session(dictation(), NOW, "home").location == "home"
    assert rules.resolve_session(dictation(), NOW, None).location == "gym"
    assert rules.resolve_session(dictation(), NOW, "garage").location == "gym"
    said = rules.resolve_session(dictation(location="gym", notes="felt good"), NOW, "home")
    assert (said.location, said.notes, "location" in said.defaults) == ("gym", "felt good", False)


# --- the commit form's session fields


def fields(**raw: str | None) -> rules.SessionFields:
    base = {"date": "2026-12-17", "start": "18:00", "duration": "70", "location": "gym", "notes": "ok"}
    d = {**base, **raw}
    return rules.session_fields_draft(
        d["date"], d["start"], d["duration"], d["location"], d["notes"], "2026-12-17"
    )


def test_valid_session_fields_give_a_naive_start_and_end() -> None:
    result = fields()
    assert (result.local_date, result.location, result.notes) == ("2026-12-17", "gym", "ok")
    assert result.start == datetime.combine(date(2026, 12, 17), time(18, 0))
    assert result.end == datetime(2026, 12, 17, 19, 10)


def test_an_empty_duration_is_zero_and_empty_notes_are_none() -> None:
    result = fields(duration="", notes="")
    assert result.end == result.start and result.notes is None


def problems(**raw: str | None) -> dict[str, str]:
    with pytest.raises(CatalogError) as caught:
        fields(**raw)
    return {p.field: p.code for p in caught.value.problems}


@pytest.mark.parametrize(
    ("raw", "field", "code"),
    [
        ({"date": ""}, "local_date", "required"),
        ({"date": "17/12/2026"}, "local_date", "bad_date"),
        ({"date": "2026-12-18"}, "local_date", "date_in_future"),
        ({"start": ""}, "start_time", "required"),
        ({"start": "7h"}, "start_time", "bad_time"),
        ({"start": "24:00"}, "start_time", "bad_time"),
        ({"duration": "721"}, "duration_min", "duration_range"),
        ({"duration": "-5"}, "duration_min", "negative"),
        ({"duration": "abc"}, "duration_min", "not_a_number"),
        ({"location": "park"}, "location", "invalid_choice"),
        ({"notes": "x" * 2001}, "notes", "too_long"),
    ],
)
def test_the_session_fields_refuse_each_bad_input(raw: dict[str, str], field: str, code: str) -> None:
    assert problems(**raw)[field] == code


def test_every_problem_is_reported_at_once() -> None:
    assert set(problems(date="x", start="y", duration="z", location="w")) == {
        "local_date", "start_time", "duration_min", "location",
    }  # fmt: skip


def test_the_longest_duration_is_accepted() -> None:
    assert fields(duration="720").end == datetime(2026, 12, 18, 6, 0)
