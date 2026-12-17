"""Session report service (V1): draft choices, commit into the open session or a new one on a chosen
day, aliases, refusals, and sets identical to hand-logged ones."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from support.fake_llm import FakeLlm

from upkeep.domain.catalog import CatalogError
from upkeep.domain.report_resolution import CommitBody, ExercisePick, SetPick
from upkeep.services import exercises, progress, session_text, sessions, templates
from upkeep.services.ai_inputs import AiInputError
from upkeep.services.session_text import ReportChoice, ReportForm, SetRefusedError
from upkeep.storage import schema as s

USER = 1
TZ = ZoneInfo("Europe/Brussels")
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)


@pytest.fixture
def ids(migrated_engine: Engine) -> dict[str, int]:
    return build_catalog(migrated_engine)


def answer(*exercises_: tuple[str, list[dict[str, object]]]) -> str:
    return json.dumps({"exercises": [{"name": n, "sets": sets} for n, sets in exercises_]})


def counted(n: int) -> FakeLlm:
    """A model reading `n` identical sets of an exercise called x."""
    return FakeLlm(answer(("x", [{"count": n, "reps": 1}])))


def submit(engine: Engine, text: str, day: str = "2026-11-03", llm: FakeLlm | None = None) -> int:
    return session_text.submit(engine, llm or FakeLlm(), USER, ReportForm(text, day), NOW, TODAY)


def commit(
    engine: Engine,
    raw_id: int,
    picks: list[ExercisePick],
    target: str | None = "new",
    day: str | None = "2026-11-03",
    now: datetime = NOW,
) -> int:
    body = CommitBody(target, day, "gym", tuple(picks))
    return session_text.commit(engine, USER, raw_id, body, now, TODAY, TZ).session_id


def pick(
    key: str, exercise_id: int, n: int, reps: str = "8", weight: str | None = None, remember: bool = False
):
    texts = {"reps": reps, **({"weight": weight} if weight else {})}
    return ExercisePick(
        key, exercise_id, remember, tuple(SetPick(f"{key}.{i}", "work", texts) for i in range(n))
    )


def rows(engine: Engine, table: sa.Table) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(table).order_by(table.c.id)))


# --- draft


def test_the_draft_resolves_rows_and_honours_page_choices(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10")
    view = session_text.draft(migrated_engine, USER, raw_id, TODAY)
    assert view.status == "parsed" and view.included == 6 and view.exercises_included == 2 and view.can_commit
    assert view.target is not None and view.target.default == "new" and view.target.open is None
    assert view.rows[0].exercise is not None and view.rows[0].exercise.id == ids["developpe_couche_barre"]
    stepped = session_text.draft(
        migrated_engine, USER, raw_id, TODAY, {"0.0": ReportChoice(step="weight:up")}
    )
    assert stepped.rows[0].sets[0].texts["weight"] != view.rows[0].sets[0].texts["weight"]
    off = session_text.draft(migrated_engine, USER, raw_id, TODAY, {"1.0": ReportChoice(included=False)})
    assert off.included == 5
    other = session_text.draft(
        migrated_engine, USER, raw_id, TODAY, {"1": ReportChoice(exercise_id=ids["dips"])}
    )
    assert other.rows[1].exercise is not None and other.rows[1].exercise.id == ids["dips"]
    none = session_text.draft(
        migrated_engine,
        USER,
        raw_id,
        TODAY,
        {f"{r}.{n}": ReportChoice(included=False) for r in (0, 1) for n in range(3)},
    )
    assert none.included == 0 and not none.can_commit


def test_a_quantity_the_exercise_does_not_record_is_flagged(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "pompes 2 fois 10 à 20 kg")
    view = session_text.draft(migrated_engine, USER, raw_id, TODAY)
    assert view.rows[0].state == "check"
    assert view.rows[0].sets[0].reasons[0].code == "not_recorded"
    assert "weight" not in view.rows[0].sets[0].texts


def test_an_unknown_exercise_is_unresolved_and_creates_nothing(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "zzzzqq 3 fois 10")
    view = session_text.draft(migrated_engine, USER, raw_id, TODAY)
    assert view.rows[0].state == "unresolved" and view.included == 0 and not view.can_commit
    assert len(exercises.list_exercises(migrated_engine, USER, include_archived=True)) == len(ids)


def test_an_empty_report_is_parsed_with_no_row(migrated_engine: Engine) -> None:
    raw_id = submit(migrated_engine, "hello", llm=FakeLlm('{"exercises": []}'))
    view = session_text.draft(migrated_engine, USER, raw_id, TODAY)
    assert view.status == "parsed" and view.rows == () and not view.can_commit
    assert session_text.recent(migrated_engine, USER)[0].exercise_count == 0


def test_the_target_defaults_to_the_open_session_of_that_day(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    sessions.start(migrated_engine, USER, None, "gym", NOW, TZ)
    same = session_text.draft(migrated_engine, USER, submit(migrated_engine, "tractions 1 fois 5"), TODAY)
    assert same.target is not None and same.target.default == "open" and same.target.open is not None
    past = session_text.draft(
        migrated_engine, USER, submit(migrated_engine, "tractions 1 fois 5", "2026-11-01"), TODAY
    )
    assert past.target is not None and past.target.default == "new" and past.target.new_note == "past"
    assert same.target.new_note == "other_open"
    assert session_text.capture_day(migrated_engine, USER, None, TODAY) == "2026-11-03"
    assert session_text.capture_day(migrated_engine, USER, "2026-10-01", TODAY) == "2026-10-01"


def test_capture_refusals_store_nothing(migrated_engine: Engine) -> None:
    for text, day in (("", "2026-11-03"), ("x" * 2001, "2026-11-03"), ("a", "2026-11-04"), ("a", "nope")):
        with pytest.raises(CatalogError):
            submit(migrated_engine, text, day)
    assert rows(migrated_engine, s.raw_input) == []


# --- commit into the open session


def test_commit_into_the_open_session_reuses_template_rows_and_menus(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    template = next(
        t.id
        for t in __import__("upkeep.services.templates", fromlist=["x"]).list_templates(migrated_engine, USER)
        if t.draft.name.startswith("Salle A")
    )
    session_id = sessions.start(migrated_engine, USER, template, "gym", NOW, TZ)
    before = rows(migrated_engine, s.session_exercise)
    raw_id = submit(migrated_engine, "x", llm=counted(2))
    commit(
        migrated_engine,
        raw_id,
        [
            pick("0", ids["developpe_couche_barre"], 2, weight="80"),
        ],
        target="open",
    )
    after = rows(migrated_engine, s.session_exercise)
    assert len([r for r in after if r.exercise_id == ids["developpe_couche_barre"]]) == 1  # slot row reused
    assert len(after) == len(before)
    menu = next(
        r for r in rows(migrated_engine, s.template_slot) if r.movement_pattern == "Tirage horizontal"
    )
    raw2 = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"reps": 1}]))))
    commit(migrated_engine, raw2, [pick("0", ids["rowing_assis_machine"], 1, weight="50")], target="open")
    picked = [r for r in rows(migrated_engine, s.session_exercise) if r.template_slot_id == menu.id]
    assert [r.exercise_id for r in picked] == [ids["rowing_assis_machine"]]
    raw3 = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"reps": 1}]))))
    commit(migrated_engine, raw3, [pick("0", ids["dips"], 1)], target="open")  # not in the plan: added
    assert any(r.exercise_id == ids["dips"] for r in rows(migrated_engine, s.session_exercise))
    for raw in rows(migrated_engine, s.raw_input):
        assert (raw.status, raw.session_id) == ("committed", session_id)
    assert {r.session_id for r in rows(migrated_engine, s.session_exercise)} == {session_id}
    assert [r.status for r in rows(migrated_engine, s.session)] == ["open"]


def test_committed_sets_equal_hand_logged_sets(migrated_engine: Engine, ids: dict[str, int]) -> None:
    bench = ids["developpe_couche_barre"]
    raw_id = submit(
        migrated_engine,
        "x",
        "2026-11-01",
        FakeLlm(answer(("bench", [{"count": 2, "reps": 5, "weight_kg": 62.5}]))),
    )
    view = session_text.draft(migrated_engine, USER, raw_id, TODAY, {"0": ReportChoice(exercise_id=bench)})
    assert dict(view.rows[0].sets[0].texts) == {"reps": "5", "weight": "62,5"}
    first = commit(migrated_engine, raw_id, [pick("0", bench, 2, "5", "62,5")], day="2026-11-01")
    second = sessions.start(migrated_engine, USER, None, "gym", NOW, TZ)
    row = sessions.pick(migrated_engine, USER, second, None, bench).current
    assert row is not None and row.row_id is not None
    for _ in range(2):
        values = {"reps": "5", "weight": "62,5"}
        sessions.confirm_set(migrated_engine, USER, second, row.row_id, "work", values, NOW)
    owner = {r.id: r.session_id for r in rows(migrated_engine, s.session_exercise)}
    by_session: dict[int, list[tuple[object, ...]]] = {first: [], second: []}
    columns = [c.name for c in s.set_entry.c if c.name not in ("id", "session_exercise_id", "completed_at")]
    for entry in rows(migrated_engine, s.set_entry):
        by_session[owner[entry.session_exercise_id]].append(tuple(getattr(entry, c) for c in columns))
    assert by_session[first] == by_session[second] and len(by_session[first]) == 2
    assert dict(zip(columns, by_session[first][0], strict=True))["weight_g"] == 62_500
    assert all(e.completed_at for e in rows(migrated_engine, s.set_entry))
    setting_columns = [c.name for c in s.exercise_setting.c if c.name not in ("id", "session_exercise_id")]
    settings: dict[int, list[tuple[object, ...]]] = {first: [], second: []}
    for item in rows(migrated_engine, s.exercise_setting):
        settings[owner[item.session_exercise_id]].append(tuple(getattr(item, c) for c in setting_columns))
    assert settings[first] == settings[second]
    shown = progress.exercise_progress(migrated_engine, USER, bench)
    first_day, second_day = sorted(shown.table.rows, key=lambda r: r.local_date)
    assert (first_day.local_date, second_day.local_date) == ("2026-11-01", "2026-11-03")
    assert first_day.values == second_day.values and any(v for v in first_day.values)
    assert shown.bests.by_reps


# --- commit into a new session


def test_today_without_an_open_session_starts_an_open_session_now(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "x", llm=counted(3))
    session_id = commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 3, "10")])
    (session,) = rows(migrated_engine, s.session)
    assert session.id == session_id and session.status == "open" and session.ended_at is None
    assert session.local_date == "2026-11-03" and session.started_at.startswith("2026-11-03T18:04:05")
    assert session.location == "gym" and session.time_zone == "Europe/Brussels"
    assert {e.completed_at for e in rows(migrated_engine, s.set_entry)} == {session.started_at}


def test_a_past_day_makes_a_closed_session_at_noon_local(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "x", "2026-10-30", FakeLlm(answer(("x", [{"reps": 1}]))))
    commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1, "10")], day="2026-10-30")
    (session,) = rows(migrated_engine, s.session)
    assert session.status == "closed" and session.local_date == "2026-10-30"
    assert session.started_at == session.ended_at and "T11:00:00" in session.started_at  # CET (UTC+1)
    assert {e.completed_at for e in rows(migrated_engine, s.set_entry)} == {session.started_at}
    summer = submit(migrated_engine, "x", "2026-07-14", FakeLlm(answer(("x", [{"reps": 1}]))))
    commit(migrated_engine, summer, [pick("0", ids["tractions"], 1, "10")], day="2026-07-14")
    assert "T10:00:00" in rows(migrated_engine, s.session)[-1].started_at  # CEST (UTC+2)


def test_a_new_target_beside_another_open_session_is_closed_and_leaves_it_untouched(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    open_id = sessions.start(migrated_engine, USER, None, "gym", NOW, TZ)
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"reps": 1}]))))
    new_id = commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1, "10")])
    by_id = {r.id: r for r in rows(migrated_engine, s.session)}
    assert new_id != open_id and by_id[new_id].status == "closed" and by_id[open_id].status == "open"
    assert by_id[open_id].ended_at is None
    assert not [r for r in rows(migrated_engine, s.session_exercise) if r.session_id == open_id]


def test_a_future_day_is_refused_and_nothing_is_written(migrated_engine: Engine, ids: dict[str, int]) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"reps": 1}]))))
    with pytest.raises(CatalogError) as caught:
        commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1)], day="2026-11-04")
    assert caught.value.problems[0].code == "date_in_future"
    assert rows(migrated_engine, s.session) == [] and rows(migrated_engine, s.raw_input)[0].status == "parsed"


def test_the_open_target_needs_an_open_session(migrated_engine: Engine, ids: dict[str, int]) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"reps": 1}]))))
    with pytest.raises(CatalogError) as caught:
        commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1)], target="open")
    assert caught.value.problems[0].code == "no_open_session"
    open_id = sessions.start(migrated_engine, USER, None, "gym", NOW, TZ)
    sessions.close(migrated_engine, USER, open_id, NOW)  # closed between the draft and the commit
    with pytest.raises(CatalogError):
        commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1)], target="open")
    assert rows(migrated_engine, s.set_entry) == []


def test_a_refused_set_names_its_key_and_rolls_everything_back(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"count": 2, "reps": 1}]))))
    good = pick("0", ids["tractions"], 2, "10")
    bad = ExercisePick("0", ids["tractions"], False, (good.sets[0], SetPick("0.1", "work", {"reps": ""})))
    with pytest.raises(SetRefusedError) as caught:
        commit(migrated_engine, raw_id, [bad])
    assert caught.value.key == "0.1"
    assert rows(migrated_engine, s.session) == [] and rows(migrated_engine, s.set_entry) == []
    assert rows(migrated_engine, s.raw_input)[0].status == "parsed"


def test_a_second_commit_and_an_unparsed_commit_are_refused(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"reps": 1}]))))
    commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1)])
    with pytest.raises(AiInputError) as caught:
        commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1)])
    assert caught.value.code == "raw_input_committed"
    failed = submit(migrated_engine, "x", llm=FakeLlm("nope"))
    with pytest.raises(AiInputError) as caught:
        commit(migrated_engine, failed, [pick("0", ids["tractions"], 1)])
    assert caught.value.code == "raw_input_not_parsed"


def test_an_archived_exercise_cannot_be_committed(migrated_engine: Engine, ids: dict[str, int]) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"reps": 1}]))))
    exercises.set_archived(migrated_engine, USER, ids["tractions"], NOW)
    with pytest.raises(CatalogError):
        commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1)])
    assert rows(migrated_engine, s.set_entry) == []


# --- aliases


def alias_names(engine: Engine, exercise_id: int) -> list[str]:
    return [r.alias for r in rows(engine, s.exercise_alias) if r.exercise_id == exercise_id]


def test_a_remembered_correction_adds_the_alias_once(migrated_engine: Engine, ids: dict[str, int]) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("zork", [{"reps": 5}]))))
    commit(migrated_engine, raw_id, [pick("0", ids["developpe_couche_barre"], 1, "5", "60", remember=True)])
    assert alias_names(migrated_engine, ids["developpe_couche_barre"]).count("zork") == 1
    again = submit(migrated_engine, "x", llm=FakeLlm(answer(("zork", [{"reps": 3}]))))
    view = session_text.draft(migrated_engine, USER, again, TODAY)
    assert view.rows[0].confidence == "high" and view.rows[0].alias is None


def test_a_correction_not_remembered_adds_nothing(migrated_engine: Engine, ids: dict[str, int]) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("zork", [{"reps": 5}]))))
    commit(migrated_engine, raw_id, [pick("0", ids["developpe_couche_barre"], 1, "5", "60")])
    assert "zork" not in alias_names(migrated_engine, ids["developpe_couche_barre"])


def test_an_alias_refused_by_its_rule_is_skipped_but_the_commit_goes_through(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("z" * 100, [{"reps": 5}]))))
    commit(
        migrated_engine, raw_id, [pick("0", ids["tractions"], 1, "5", remember=True)]
    )  # too long for an alias
    assert "z" * 100 not in alias_names(migrated_engine, ids["tractions"])
    assert (
        len(rows(migrated_engine, s.set_entry)) == 1
        and rows(migrated_engine, s.raw_input)[0].status == "committed"
    )


def test_remember_on_an_exercise_archived_with_a_live_row_skips_the_alias(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    template = next(
        t.id for t in templates.list_templates(migrated_engine, USER) if t.draft.name.startswith("Salle A")
    )
    sessions.start(migrated_engine, USER, template, "gym", NOW, TZ)
    first = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"reps": 1}]))))
    commit(migrated_engine, first, [pick("0", ids["developpe_couche_barre"], 1, weight="80")], target="open")
    exercises.set_archived(migrated_engine, USER, ids["developpe_couche_barre"], NOW)
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("zork", [{"reps": 5}]))))
    commit(
        migrated_engine,
        raw_id,
        [pick("0", ids["developpe_couche_barre"], 1, "5", "60", remember=True)],
        target="open",
    )
    assert "zork" not in alias_names(migrated_engine, ids["developpe_couche_barre"])
    assert rows(migrated_engine, s.raw_input)[-1].status == "committed"


def test_remember_on_an_unmatched_row_with_the_automatic_pick_adds_no_alias(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("tractions", [{"reps": 5}]))))
    commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1, "5", remember=True)])
    assert rows(migrated_engine, s.exercise_alias) == [] or "tractions" not in alias_names(
        migrated_engine, ids["tractions"]
    )


# --- life cycle


def test_discarding_a_committed_report_keeps_its_sets(migrated_engine: Engine, ids: dict[str, int]) -> None:
    raw_id = submit(migrated_engine, "x", llm=counted(2))
    session_id = commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 2, "10")])
    session_text.discard(migrated_engine, USER, raw_id, NOW)
    assert len(rows(migrated_engine, s.set_entry)) == 2 and rows(migrated_engine, s.raw_input)[0].deleted_at
    assert session_text.recent(migrated_engine, USER) == []
    assert rows(migrated_engine, s.session)[0].id == session_id


def test_the_draft_of_a_committed_report_links_its_session(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = submit(migrated_engine, "x", llm=FakeLlm(answer(("x", [{"reps": 1}]))))
    session_id = commit(migrated_engine, raw_id, [pick("0", ids["tractions"], 1, "10")])
    view = session_text.draft(migrated_engine, USER, raw_id, TODAY)
    assert (view.session_id, view.session_live, view.status) == (session_id, True, "committed")
    sessions.delete_session(migrated_engine, USER, session_id, NOW)
    assert session_text.draft(migrated_engine, USER, raw_id, TODAY).session_live is False
