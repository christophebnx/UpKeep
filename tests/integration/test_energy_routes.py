"""E1 routes: the day energy panel and its states, `PATCH /seances/{id}/energie`, the exercise form's
energy fields, and invariant 9 (no energy figure stored)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import body, energy, exercises, nutrition_plans, profile, sessions
from upkeep.services.body import MeasurementForm
from upkeep.services.exercises import ExerciseForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
USER = 1
HTMX = {"hx-request": "true"}
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
START = datetime(2026, 11, 2, 17, 0, 0, tzinfo=UTC)
DAY = "2026-11-02"
NBSP = "\N{NO-BREAK SPACE}"


def _plain(text: str) -> str:
    return text.replace(NBSP, "").replace("\N{NARROW NO-BREAK SPACE}", "")


def _weight(engine: Engine, value: str = "100", day: str = "2026-10-30") -> None:
    body.create(engine, USER, "body.weight", MeasurementForm(value, day), "2026-11-03", NOW)


def _plan(engine: Engine) -> None:
    nutrition_plans.create(engine, USER, PlanForm(None, "2026-10-25", None, {"energy": "2200"}), NOW)


def _full_profile(engine: Engine) -> None:
    profile.save_profile(engine, USER, profile.ProfileForm("180", "1979-06-01", "male", "1,2"), "2026-11-03")


def _session(
    engine: Engine, *, method: str | None = "per_km", set_values: dict[str, str] | None = None
) -> int:
    course = exercises.create(engine, USER, ExerciseForm("Course", "cardio", "gym", energy_method=method))
    session_id = sessions.start(engine, USER, None, "gym", START, UTC)
    row = sessions.pick(engine, USER, session_id, None, course).block
    assert row is not None
    values = {"duration": "60:00", "distance": "8"} if set_values is None else set_values
    sessions.confirm_set(engine, USER, session_id, row.id, "work", values, START)
    sessions.close(engine, USER, session_id, START + timedelta(hours=1))
    return session_id


def _panel(client: TestClient, day: str = DAY) -> str:
    page = client.get(f"/nutrition/{day}", headers=PAGE).text
    start = page.index('id="jour-energie"')
    return page[start : page.index("</section>", start)]


def _energy_row(engine: Engine) -> tuple[object, object]:
    with engine.connect() as connection:
        row = connection.execute(sa.select(schema.session.c.measured_kcal, schema.session.c.source)).one()
    return tuple(row)  # type: ignore[return-value]


# --- the day panel and its states


def test_no_plan_has_no_target_but_keeps_the_rest(client: TestClient, migrated_engine: Engine) -> None:
    _weight(migrated_engine)
    _full_profile(migrated_engine)
    _session(migrated_engine)
    panel = _panel(client)
    assert TEXT("energy.no_target") in panel
    assert TEXT("energy.remaining") not in panel
    assert "705" in _plain(panel)  # Mifflin basal 1895


def test_no_session_shows_the_plan_base_and_no_session_text(
    client: TestClient, migrated_engine: Engine
) -> None:
    _weight(migrated_engine)
    _plan(migrated_engine)
    panel = _panel(client)
    assert TEXT("energy.no_session") in panel
    assert "2200" in _plain(panel) and "energy-sessions" not in panel


def test_no_weight_flags_the_target_and_links_the_body_page(
    client: TestClient, migrated_engine: Engine
) -> None:
    _plan(migrated_engine)
    _full_profile(migrated_engine)
    panel = _panel(client)
    assert TEXT("energy.missing.weight") in panel
    assert 'href="/corps"' in panel
    assert TEXT("energy.target_without_exercise") in panel
    assert "2200" in _plain(panel)


def test_incomplete_profile_asks_to_complete_it(client: TestClient, migrated_engine: Engine) -> None:
    _weight(migrated_engine)
    _plan(migrated_engine)
    session_id = _session(migrated_engine)
    panel = _panel(client)
    assert 'href="/reglages"' in panel and TEXT("energy.complete_profile") in panel
    assert TEXT("energy.missing.weight") not in panel
    assert f'href="/seances/{session_id}"' in panel
    assert TEXT("energy.net_unknown") in panel  # an estimate without basal has no net


def test_per_km_without_a_distance_says_so_and_counts_nothing(
    client: TestClient, migrated_engine: Engine
) -> None:
    _weight(migrated_engine)
    _full_profile(migrated_engine)
    _plan(migrated_engine)
    _session(migrated_engine, set_values={"duration": "60:00"})
    panel = _panel(client)
    assert "Course" in panel
    assert "distance" in panel.lower()
    assert "2200" in _plain(panel)  # the session adds nothing


def test_a_measured_override_shows_its_source_on_the_day_panel(
    client: TestClient, migrated_engine: Engine
) -> None:
    _weight(migrated_engine)
    _full_profile(migrated_engine)
    _plan(migrated_engine)
    session_id = _session(migrated_engine)
    saved = client.patch(
        f"/seances/{session_id}/energie", json={"measured_kcal": "650", "source": "manual"}, headers=HTMX
    )
    assert saved.status_code == 200
    panel = _panel(client)
    assert TEXT("energy.source.manual") in panel and "650" in panel and "800" in panel
    assert _energy_row(migrated_engine) == (650, "manual")


def test_the_panel_is_refreshed_out_of_band_after_an_entry(
    client: TestClient, migrated_engine: Engine
) -> None:
    from upkeep.services import food_log, foods
    from upkeep.services.food_log import EntryInput
    from upkeep.services.foods import FoodForm

    _weight(migrated_engine)
    food = foods.create(migrated_engine, USER, FoodForm("Riz", "cooked", None, {"energy": "130"}), NOW)
    answer = client.post(
        f"/nutrition/{DAY}/entrees",
        json={"meal": "lunch", "food_id": str(food), "grams": "100"},
        headers=HTMX,
    )
    assert answer.status_code == 200 and "jour-energie" in answer.text
    del food_log, EntryInput


# --- PATCH /seances/{id}/energie


def test_patch_sets_clears_and_accepts_both_sources(client: TestClient, migrated_engine: Engine) -> None:
    session_id = _session(migrated_engine)
    url = f"/seances/{session_id}/energie"
    for source in ("device", "manual"):
        answer = client.patch(url, json={"measured_kcal": "700", "source": source}, headers=HTMX)
        assert answer.status_code == 200 and "aria-invalid" not in answer.text
        assert _energy_row(migrated_engine) == (700, source)
    cleared = client.patch(url, json={"measured_kcal": "", "source": ""}, headers=HTMX)
    assert cleared.status_code == 200
    assert _energy_row(migrated_engine) == (None, None)
    again = client.patch(url, json={"measured_kcal": None}, headers=HTMX)  # clearing twice is fine
    assert again.status_code == 200


def test_patch_without_a_source_keeps_it_unknown(client: TestClient, migrated_engine: Engine) -> None:
    session_id = _session(migrated_engine)
    client.patch(f"/seances/{session_id}/energie", json={"measured_kcal": "650"}, headers=HTMX)
    assert _energy_row(migrated_engine) == (650, None)


@pytest.mark.parametrize("kcal", ["0", "-5", "5001", "6000", "abc", "12,5", "1e3"])
def test_patch_refuses_invalid_kcal_and_writes_nothing(
    client: TestClient, migrated_engine: Engine, kcal: str
) -> None:
    session_id = _session(migrated_engine)
    client.patch(
        f"/seances/{session_id}/energie", json={"measured_kcal": "650", "source": "device"}, headers=HTMX
    )
    refused = client.patch(
        f"/seances/{session_id}/energie", json={"measured_kcal": kcal, "source": "device"}, headers=HTMX
    )
    assert refused.status_code == 200 and 'aria-invalid="true"' in refused.text
    assert _energy_row(migrated_engine) == (650, "device")


@pytest.mark.parametrize("kcal", ["1", "5000"])
def test_patch_accepts_the_range_bounds(client: TestClient, migrated_engine: Engine, kcal: str) -> None:
    session_id = _session(migrated_engine)
    answer = client.patch(f"/seances/{session_id}/energie", json={"measured_kcal": kcal}, headers=HTMX)
    assert answer.status_code == 200 and _energy_row(migrated_engine)[0] == int(kcal)


def test_patch_refuses_an_unknown_source(client: TestClient, migrated_engine: Engine) -> None:
    session_id = _session(migrated_engine)
    refused = client.patch(
        f"/seances/{session_id}/energie", json={"measured_kcal": "650", "source": "watch"}, headers=HTMX
    )
    assert refused.status_code == 200 and "energie-source-erreur" in refused.text
    assert _energy_row(migrated_engine) == (None, None)


def test_patch_on_an_open_session_is_accepted(client: TestClient, migrated_engine: Engine) -> None:
    session_id = sessions.start(migrated_engine, USER, None, "gym", START, UTC)
    answer = client.patch(
        f"/seances/{session_id}/energie", json={"measured_kcal": "300", "source": "device"}, headers=HTMX
    )
    assert answer.status_code == 200
    assert _energy_row(migrated_engine) == (300, "device")


def test_patch_on_a_deleted_or_unknown_session_is_404(client: TestClient, migrated_engine: Engine) -> None:
    session_id = _session(migrated_engine)
    sessions.delete_session(migrated_engine, USER, session_id, NOW)
    for target in (session_id, 4242):
        answer = client.patch(f"/seances/{target}/energie", json={"measured_kcal": "650"}, headers=HTMX)
        assert answer.status_code == 404
    assert client.patch("/seances/0/energie", json={}, headers=HTMX).status_code == 404
    assert client.patch("/seances/99999999999999999999/energie", json={}, headers=HTMX).status_code == 404


def test_patch_security(client: TestClient, unpaired_client: TestClient, migrated_engine: Engine) -> None:
    session_id = _session(migrated_engine)
    url = f"/seances/{session_id}/energie"
    form = client.patch(url, data={"measured_kcal": "650"}, headers=HTMX)
    assert form.status_code == 415
    foreign = client.patch(
        url, json={"measured_kcal": "650"}, headers={**HTMX, "origin": "https://evil.example"}
    )
    assert foreign.status_code == 403
    bad_host = client.patch(url, json={"measured_kcal": "650"}, headers={**HTMX, "host": "evil.example"})
    assert bad_host.status_code in (400, 403)
    assert client.patch(url, json=["x"], headers=HTMX).status_code == 422
    assert _energy_row(migrated_engine) == (None, None)
    del unpaired_client


def test_patch_unpaired_is_refused(settings, migrated_engine: Engine) -> None:  # type: ignore[no-untyped-def]
    from upkeep.web.app import create_app

    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False)
    with TestClient(app) as bare:
        answer = bare.patch("/seances/1/energie", json={"measured_kcal": "650"}, headers=HTMX)
    assert answer.status_code in (401, 403)


# --- exercise form


def _exercise_rows(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as connection:
        rows = connection.execute(
            sa.select(schema.exercise.c.name, schema.exercise.c.energy_method, schema.exercise.c.met_tenths)
        ).all()
    return [tuple(r) for r in rows]


def _new(client: TestClient, **fields: str) -> object:
    body_ = {"name": "Rame", "category": "cardio", "location": "gym", **fields}
    return client.post("/exercices", json=body_, headers=HTMX)


@pytest.mark.parametrize(
    ("fields", "stored"),
    [
        ({}, (None, None)),
        ({"energy_method": "per_km"}, ("per_km", None)),
        ({"energy_method": "none"}, ("none", None)),
        ({"energy_method": "met", "met": "1"}, ("met", 10)),
        ({"energy_method": "met", "met": "20"}, ("met", 200)),
        ({"energy_method": "met", "met": "7,5"}, ("met", 75)),
        ({"energy_method": "met"}, ("met", None)),
        ({"energy_method": "", "met": ""}, (None, None)),
    ],
)
def test_exercise_form_stores_method_and_met(
    client: TestClient, migrated_engine: Engine, fields: dict[str, str], stored: tuple[object, object]
) -> None:
    assert _new(client, **fields).status_code == 204  # type: ignore[attr-defined]
    assert _exercise_rows(migrated_engine) == [("Rame", *stored)]


@pytest.mark.parametrize(
    ("fields", "field_id"),
    [
        ({"energy_method": "met", "met": "0,9"}, "energie-met"),
        ({"energy_method": "met", "met": "20,1"}, "energie-met"),
        ({"energy_method": "met", "met": "8,25"}, "energie-met"),
        ({"energy_method": "met", "met": "abc"}, "energie-met"),
        ({"energy_method": "swim"}, "energie-methode"),
    ],
)
def test_exercise_form_refuses_bad_energy_values_and_writes_nothing(
    client: TestClient, migrated_engine: Engine, fields: dict[str, str], field_id: str
) -> None:
    refused = _new(client, **fields)
    assert refused.status_code == 200 and 'aria-invalid="true"' in refused.text  # type: ignore[attr-defined]
    assert field_id in refused.text  # type: ignore[attr-defined]
    assert _exercise_rows(migrated_engine) == []


def test_met_range_error_names_the_bounds(client: TestClient) -> None:
    refused = _new(client, energy_method="met", met="25")
    assert "1,0" in refused.text and "20,0" in refused.text  # type: ignore[attr-defined]


def test_the_form_hint_lists_the_category_defaults(client: TestClient) -> None:
    page = client.get("/exercices/nouveau", headers=PAGE).text
    assert "3,5" in page and "6,0" in page and "8,0" in page
    assert 'name="energy_method"' in page and 'name="met"' in page


def test_the_detail_shows_the_effective_setting_and_edit_keeps_the_met(
    client: TestClient, migrated_engine: Engine
) -> None:
    default = exercises.create(migrated_engine, USER, ExerciseForm("Squat", "strength", "gym"))
    assert "3,5" in client.get(f"/exercices/{default}", headers=PAGE).text
    custom = exercises.create(
        migrated_engine, USER, ExerciseForm("Vélo", "cardio", "gym", energy_method="met", met="8")
    )
    page = client.get(f"/exercices/{custom}", headers=PAGE).text
    assert "8,0" in page
    switched = client.patch(
        f"/exercices/{custom}",
        json={"name": "Vélo", "category": "cardio", "location": "gym", "energy_method": "none", "met": "8"},
        headers=HTMX,
    )
    assert switched.status_code == 200
    assert _exercise_rows(migrated_engine)[-1] == ("Vélo", "none", 80)  # MET kept when method changes
    refused = client.patch(
        f"/exercices/{custom}",
        json={"name": "Vélo", "category": "cardio", "location": "gym", "energy_method": "met", "met": "99"},
        headers=HTMX,
    )
    assert 'aria-invalid="true"' in refused.text
    assert _exercise_rows(migrated_engine)[-1] == ("Vélo", "none", 80)


def test_the_exercise_form_is_json_only(client: TestClient) -> None:
    form = client.post(
        "/exercices", data={"name": "X", "category": "cardio", "location": "gym"}, headers=HTMX
    )
    assert form.status_code == 415


# --- invariant 9


def test_only_the_five_energy_columns_exist() -> None:
    new = {
        "exercise": {"energy_method", "met_tenths"},
        "session": {"measured_kcal", "source"},
    }
    for table, columns in new.items():
        assert columns <= set(schema.metadata.tables[table].c.keys())
    words = ("kcal", "met_", "burn", "gross", "expend", "balance", "basal", "energy")
    found = {
        (table.name, column.name)
        for table in schema.metadata.tables.values()
        for column in table.c
        if any(word in column.name for word in words)
    }
    nutrition = {"food", "nutrition_plan"}  # nutrient columns, not expenditure
    assert {pair for pair in found if pair[0] not in nutrition} == {
        ("exercise", "energy_method"),
        ("exercise", "met_tenths"),
        ("session", "measured_kcal"),
    }, found


def test_reading_energy_writes_nothing(client: TestClient, migrated_engine: Engine) -> None:
    _weight(migrated_engine)
    _full_profile(migrated_engine)
    _plan(migrated_engine)
    session_id = _session(migrated_engine)
    statements: list[str] = []

    @sa.event.listens_for(migrated_engine, "before_cursor_execute")
    def record(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
        statements.append(statement.lstrip().split(None, 1)[0].upper())

    with migrated_engine.connect() as connection:
        found = energy.days_energy(connection, USER, date(2026, 10, 1), date(2026, 11, 30))
    energy.day_energy(migrated_engine, USER, date(2026, 11, 2))
    energy.session_block(migrated_engine, USER, session_id)
    client.get(f"/nutrition/{DAY}", headers=PAGE)
    assert found[date(2026, 11, 2)].exercise_net == 705
    assert not {"INSERT", "UPDATE", "DELETE"} & set(statements)
