"""P1 « Done when » (D-380 to D-385): the evolution of sets, reps and variables of one exercise,
through the services that log it and the TestClient."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.domain.catalog import ValueInput
from upkeep.services import exercises, history, progress, sessions, variables
from upkeep.services.exercises import ExerciseForm
from upkeep.services.sessions import SummaryView
from upkeep.services.variables import VariableForm
from upkeep.storage import sessions as queries
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
USER = 1
OTHER = 2
NOW = datetime(2026, 11, 3, 8, 0, tzinfo=UTC)
FIRST_DAY = NOW - timedelta(days=2)
CHIP = re.compile(
    r'<a class="button" href="/progression/\d+\?serie=(\w+)#evolution-seances"( aria-current="true")?>'
)

Sets = list[dict[str, str]]


def make(engine: Engine, name: str, category: str = "strength", user: int = USER) -> int:
    return exercises.create(engine, user, ExerciseForm(name, category, "gym"))


def logged(
    engine: Engine,
    when: datetime,
    exercise_id: int,
    items: Sets,
    settings: dict[str, str] | None = None,
) -> int:
    session_id = sessions.start(engine, USER, None, "gym", when, UTC)
    block = sessions.pick(engine, USER, session_id, None, exercise_id).block
    assert block is not None
    for number, item in enumerate(items, start=1):
        values = dict(item)
        kind = values.pop("type", "work")
        at = when + timedelta(minutes=number)
        sessions.confirm_set(engine, USER, session_id, block.id, kind, values, at)
    if settings is not None:
        sessions.save_settings(engine, USER, session_id, block.id, settings)
    sessions.close(engine, USER, session_id, when + timedelta(hours=1))
    return session_id


def lift(reps: int, kg: str, kind: str = "work", **extra: str) -> dict[str, str]:
    return {"reps": str(reps), "weight": kg, "type": kind, **extra}


def chart(client: TestClient, exercise_id: int, key: str) -> dict[str, Any]:
    response = client.get(f"/api/progression/{exercise_id}/seances?serie={key}")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def values(client: TestClient, exercise_id: int, key: str) -> list[float]:
    return chart(client, exercise_id, key)["series"][0]["values"]


def chips(html: str) -> list[tuple[str, bool]]:
    return [(key, bool(current)) for key, current in CHIP.findall(html)]


def page(client: TestClient, exercise_id: int, query: str = "") -> str:
    response = client.get(f"/progression/{exercise_id}{query}", headers=PAGE)
    assert response.status_code == 200
    return response.text


@pytest.fixture
def squat(migrated_engine: Engine) -> int:
    exercise = make(migrated_engine, "Squat")
    day_1 = [lift(10, "40", "warmup"), lift(8, "60"), lift(8, "62,5"), lift(1, "80", "rm_test")]
    logged(migrated_engine, FIRST_DAY, exercise, day_1)
    logged(migrated_engine, NOW, exercise, [lift(6, "70"), lift(5, "70")])
    logged(migrated_engine, NOW + timedelta(hours=3), exercise, [lift(4, "72,5")])
    return exercise


def test_sets_reps_and_load_per_day(client: TestClient, squat: int) -> None:
    assert values(client, squat, "sets") == [3, 3]
    assert values(client, squat, "total_reps") == [17, 15]
    assert values(client, squat, "best_reps") == [8, 6]
    load = chart(client, squat, "top_load")
    assert load["series"][0]["values"] == [80.0, 72.5]
    assert load["series"][0]["texts"] == ["80", "72,5"]
    assert (load["unit"], load["axis"]) == (TEXT("unit.kg"), TEXT("progress.axis.weight"))
    html = page(client, squat)
    assert chips(html) == [("sets", True), ("total_reps", False), ("best_reps", False), ("top_load", False)]
    assert f"/api/progression/{squat}/seances?serie=sets" in html
    assert 'class="visually-hidden">' + TEXT("progress.evolution.series.sets") + "</h3>" in html


def test_values_match_the_session_detail(client: TestClient, migrated_engine: Engine, squat: int) -> None:
    with migrated_engine.connect() as connection:
        rows = queries.record_history(connection, USER, squat)
    days = sorted({row.local_date for row in rows})
    expected = [[row for row in rows if row.local_date == day] for day in days]

    assert values(client, squat, "sets") == [len(group) for group in expected]
    assert values(client, squat, "top_load") == [max(r.weight_g for r in g) / 1000 for g in expected]
    assert values(client, squat, "best_reps") == [max(r.reps for r in g) for g in expected]


def linked(engine: Engine, exercise_id: int, form: VariableForm) -> str:
    variable = variables.create(engine, USER, form)
    exercises.add_field(engine, USER, exercise_id, variable_id=variable)
    return f"var_{variable}"


def test_numeric_variables_have_a_series(client: TestClient, migrated_engine: Engine) -> None:
    press = make(migrated_engine, "Presse")
    bell = linked(migrated_engine, press, VariableForm("Kettlebell", "weight", "set"))
    seat = linked(migrated_engine, press, VariableForm("Siège", "int", "setting"))
    notch = linked(migrated_engine, press, VariableForm("Hauteur", "decimal", "setting", "cran", "1"))
    grip = linked(
        migrated_engine,
        press,
        VariableForm("Prise", "enum", "set", values=(ValueInput("Large"), ValueInput("Serrée"))),
    )
    flag = linked(migrated_engine, press, VariableForm("Ceinture", "bool", "setting"))
    logged(migrated_engine, FIRST_DAY, press, [lift(8, "50", **{bell: "16"})], {seat: "3", notch: "7,5"})
    logged(migrated_engine, NOW, press, [lift(8, "50", **{bell: "24"})], {seat: "4"})
    logged(migrated_engine, NOW + timedelta(hours=3), press, [lift(8, "50", **{bell: "20"})], {seat: "6"})

    assert values(client, press, bell) == [16.0, 24.0]
    assert values(client, press, seat) == [3, 6]
    decimal = chart(client, press, notch)
    assert decimal["series"][0]["values"][0] == 7.5 and decimal["series"][0]["texts"][0] == "7,5"
    assert (decimal["axis"], decimal["unit"]) == ("Hauteur", "cran")
    html = page(client, press, f"?serie={seat}")
    keys = [key for key, _ in chips(html)]
    assert keys[4:] == [bell, seat, notch] and grip not in keys and flag not in keys
    assert (seat, True) in chips(html)
    assert TEXT("progress.evolution.setting_note") in html
    assert TEXT("progress.evolution.set_value_note") in page(client, press, f"?serie={bell}")


def test_cardio_shows_duration_and_distance(client: TestClient, migrated_engine: Engine) -> None:
    run = make(migrated_engine, "Course", "cardio")
    for days, start in ((2, 0), (0, 0), (0, 3)):
        when = NOW - timedelta(days=days) + timedelta(hours=start)
        logged(migrated_engine, when, run, [{"duration": "10:00", "distance": "2"}])

    duration = chart(client, run, "total_duration")
    assert duration["series"][0]["values"] == [600, 1200]
    assert duration["scale"] == "duration" and duration["step"]
    assert values(client, run, "total_distance") == [2.0, 4.0]
    html = page(client, run, "?serie=total_duration")
    assert TEXT("progress.evolution.latest", value="20 min") in html.replace("\u00a0", " ")


def test_unknown_series_and_exercises(client: TestClient, migrated_engine: Engine, squat: int) -> None:
    assert chips(page(client, squat, "?serie=nothing"))[0] == ("sets", True)
    base = f"/api/progression/{squat}/seances"
    for path in (base, f"{base}?serie=nothing", f"{base}?serie=total_distance"):
        assert client.get(path).status_code == 404
    foreign = make(migrated_engine, "Autre", user=OTHER)
    assert client.get(f"/api/progression/{foreign}/seances?serie=sets").status_code == 404
    evil = client.get(f"{base}?serie=sets", headers={"origin": "http://evil.example"})
    assert evil.status_code == 403


def test_no_counted_set_and_single_day(client: TestClient, migrated_engine: Engine) -> None:
    empty = make(migrated_engine, "Vide")
    html = page(client, empty)
    assert TEXT("progress.evolution.empty") in html
    assert "chart-switch" not in html and "seances-serie" not in html

    once = make(migrated_engine, "Une fois")
    logged(migrated_engine, NOW, once, [lift(5, "60")])
    html = page(client, once)
    assert TEXT("progress.chart_one_point") in html and TEXT("progress.evolution.latest", value="1") in html
    assert "seances-legende" in html and "/seances?serie=" not in html


def test_service_reads_agree_and_queries_do_not_grow(migrated_engine: Engine, squat: int) -> None:
    view = progress.exercise_progress(migrated_engine, USER, squat)

    assert view.evolution == progress.evolution_data(migrated_engine, USER, squat)

    def statements() -> int:
        count = []
        listener = lambda *args: count.append(1)  # noqa: E731
        sa.event.listen(migrated_engine, "before_cursor_execute", listener)
        progress.evolution_data(migrated_engine, USER, squat)
        sa.event.remove(migrated_engine, "before_cursor_execute", listener)
        return len(count)

    before = statements()
    for days in range(5, 15):
        logged(migrated_engine, NOW - timedelta(days=days), squat, [lift(5, "50")])
    assert statements() == before


def test_settings_history_orders_and_filters(migrated_engine: Engine) -> None:
    press = make(migrated_engine, "Presse")
    seat = linked(migrated_engine, press, VariableForm("Siège", "int", "setting"))
    variable = int(seat.removeprefix("var_"))
    later = logged(migrated_engine, NOW, press, [lift(8, "50")], {seat: "5"})
    earlier = logged(migrated_engine, FIRST_DAY, press, [lift(8, "50")], {seat: "3"})
    deleted = logged(migrated_engine, NOW + timedelta(hours=3), press, [lift(8, "50")], {seat: "9"})
    sessions.delete_session(migrated_engine, USER, deleted, NOW + timedelta(days=1))

    with migrated_engine.connect() as connection:
        found = queries.settings_history(connection, USER, press)
        assert queries.settings_history(connection, OTHER, press) == []

    assert [(row[0], row[2], row[3]) for row in found] == [(earlier, variable, 3), (later, variable, 5)]


def test_values_match_history_and_session_detail_pages(
    client: TestClient, migrated_engine: Engine, squat: int
) -> None:
    items = [item for month in history.history_page(migrated_engine, USER).months for item in month.items]
    days = sorted({item.local_date for item in items})
    counted, loads, reps = [], [], []
    for day in days:
        of_day = [item for item in items if item.local_date == day]
        details = [sessions.show(migrated_engine, USER, item.id) for item in of_day]
        shown = [
            entry.facts
            for detail in details
            if isinstance(detail, SummaryView)
            for row in detail.rows
            for entry in row.sets
            if entry.facts.type != "warmup"
        ]
        counted.append(sum(item.sets for item in of_day))
        loads.append(max(int(facts.value("weight") or 0) for facts in shown) / 1000)
        reps.append(sum(int(facts.value("reps") or 0) for facts in shown))

    assert values(client, squat, "sets") == counted
    assert values(client, squat, "top_load") == loads
    assert values(client, squat, "total_reps") == reps


def test_archived_and_unlinked_variables_have_no_series(client: TestClient, migrated_engine: Engine) -> None:
    press = make(migrated_engine, "Presse")
    seat = linked(migrated_engine, press, VariableForm("Siège", "int", "setting"))
    notch = linked(migrated_engine, press, VariableForm("Cran", "int", "setting"))
    logged(migrated_engine, NOW, press, [lift(8, "50")], {seat: "3", notch: "4"})
    assert {seat, notch} <= {key for key, _ in chips(page(client, press))}

    variables.set_archived(migrated_engine, USER, int(seat.removeprefix("var_")), NOW)
    detail = exercises.get_detail(migrated_engine, USER, press)
    notch_id = int(notch.removeprefix("var_"))
    field = next(item for item in detail.fields if item.variable and item.variable.id == notch_id)
    exercises.remove_field(migrated_engine, USER, press, field.id)

    keys = [key for key, _ in chips(page(client, press))]
    assert seat not in keys and notch not in keys
    for key in (seat, notch):
        assert client.get(f"/api/progression/{press}/seances?serie={key}").status_code == 404


def test_deleted_sets_and_sessions_and_warmup_only_days_are_not_charted(
    client: TestClient, migrated_engine: Engine, squat: int
) -> None:
    logged(migrated_engine, NOW - timedelta(days=5), squat, [lift(10, "20", "warmup")])
    gone = logged(migrated_engine, NOW - timedelta(days=4), squat, [lift(5, "200")])
    sessions.delete_session(migrated_engine, USER, gone, NOW)
    kept = logged(migrated_engine, NOW - timedelta(days=3), squat, [lift(5, "50"), lift(5, "150")])
    detail = sessions.show(migrated_engine, USER, kept)
    assert isinstance(detail, SummaryView)
    heavy = detail.rows[0].sets[1].id
    sessions.delete_set(migrated_engine, USER, heavy, NOW, require_open=False)

    load = chart(client, squat, "top_load")
    assert load["series"][0]["values"] == [50.0, 80.0, 72.5]
    assert values(client, squat, "sets") == [1, 3, 3]


def test_a_day_without_a_set_value_has_no_point_and_time_and_distance_variables_format(
    client: TestClient, migrated_engine: Engine
) -> None:
    sled = make(migrated_engine, "Traineau")
    pause = linked(migrated_engine, sled, VariableForm("Pause", "duration", "set"))
    path = linked(migrated_engine, sled, VariableForm("Couloir", "distance", "setting"))
    logged(migrated_engine, FIRST_DAY, sled, [lift(5, "50", **{pause: "1:30"})], {path: "0,02"})
    logged(migrated_engine, NOW - timedelta(days=1), sled, [lift(5, "50")])
    logged(migrated_engine, NOW, sled, [lift(5, "50", **{pause: "2:00"})], {path: "0,03"})

    waited = chart(client, sled, pause)
    assert waited["series"][0]["values"] == [90, 120] and len(waited["labels"]) == 2
    assert (waited["scale"], waited["unit"]) == ("duration", "") and waited["step"]
    lane = chart(client, sled, path)
    # the middle day's row carries the previous setting (D-062 prefill): it is a stored fact
    assert lane["series"][0]["values"] == [0.02, 0.02, 0.03] and lane["unit"] == TEXT("unit.km")


def test_scripts_load_when_only_the_evolution_has_two_days(
    client: TestClient, migrated_engine: Engine
) -> None:
    light = make(migrated_engine, "Longues series")
    logged(migrated_engine, FIRST_DAY, light, [lift(60, "20")])
    logged(migrated_engine, NOW, light, [lift(60, "20")])
    html = page(client, light)

    assert f'data-chart-src="/api/progression/{light}"' not in html  # no estimate above 12 reps
    assert f"/api/progression/{light}/seances?serie=sets" in html
    assert "progress-chart.js" in html and "chart.umd.min.js" in html


@pytest.mark.parametrize("path", ["/api/progression/{}/seances?serie=sets", "/progression/{}"])
def test_unknown_ids_are_404(client: TestClient, path: str) -> None:
    assert client.get(path.format(987654), headers=PAGE).status_code == 404
    assert client.get(path.format("9" * 30), headers=PAGE).status_code == 404


def test_unpaired_evolution_json_leaks_nothing(
    unpaired_client: TestClient, migrated_engine: Engine, squat: int
) -> None:
    url = f"/api/progression/{squat}/seances?serie=sets"
    response = unpaired_client.get(url, follow_redirects=False)

    assert response.status_code in (303, 401)
    assert "series" not in response.text and "labels" not in response.text
