"""A small database holding a row in every table (L6 export and restore tests): the test
catalog, variables of each kind (enum with a retired key, decimal, setting, text), an archived
exercise, variable and template, a removed slot, a session logged after the fact, closed, open and
soft-deleted sessions with settings, set values and a soft-deleted set, live and deleted measured
RMs, goals (live, reached, soft-deleted), body measurements (with and without provenance, a note,
a soft-deleted one),
nutrition plans (closed, open-ended, soft-deleted), food exclusions (food, term, soft-deleted),
foods (one with every nutrient, two aliases, a live and a removed portion; one with unknown
nutrients; one archived; a CIQUAL food and its personal copy), app settings (formula, profile), a
paired device, a revoked one and their pairing codes, and text that CSV must quote (`;`, quotes, a
newline). Written through the services and the storage queries, like the app writes them."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from support.catalog import build_catalog
from support.fake_llm import FakeLlm
from upkeep.domain.catalog import ValueInput
from upkeep.domain.ciqual import CiqualFood
from upkeep.domain.foods import Nutrients
from upkeep.domain.meal_resolution import CommitBody, CommitItem
from upkeep.domain.report_resolution import CommitBody as ReportCommitBody
from upkeep.domain.report_resolution import ExercisePick, SetPick
from upkeep.domain.timestamps import to_text
from upkeep.services import (
    body,
    devices,
    exclusions,
    exercises,
    food_log,
    foods,
    goals,
    macro_sets,
    meal_text,
    profile,
    progress,
    recipes,
    session_text,
    sessions,
    templates,
    variables,
)
from upkeep.services import (
    nutrition_plans as plans,
)
from upkeep.services.aiport_settings import AiportForm, AiportRuntime
from upkeep.services.body import MeasurementForm
from upkeep.services.exclusions import ExclusionForm
from upkeep.services.exercises import ExerciseForm
from upkeep.services.food_log import EntryInput, QuickInput
from upkeep.services.foods import FoodForm
from upkeep.services.goals import GoalForm
from upkeep.services.llm import LlmError
from upkeep.services.macro_sets import MacroSetForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.services.profile import ProfileForm
from upkeep.services.recipes import RecipeForm
from upkeep.services.templates import TemplateForm
from upkeep.services.variables import VariableForm
from upkeep.storage import foods as food_queries
from upkeep.storage import rm, schema
from upkeep.storage import sessions as queries

USER = 1
NOW = datetime(2026, 11, 3, 18, 42, tzinfo=UTC)
QUOTED_NOTE = 'Prise « large »; "serrée"\nsuite'


def _variables(engine: Engine) -> dict[str, int]:
    grip = variables.create(
        engine,
        USER,
        VariableForm(
            label="Prise",
            var_type="enum",
            scope="set",
            values=(ValueInput("Large"), ValueInput("Serrée"), ValueInput("Neutre")),
        ),
    )
    keys = sorted(variables.get_detail(engine, USER, grip).draft.enum_values, key=lambda value: value.label)
    neutral = next(value.key for value in keys if value.label == "Neutre")
    variables.update(
        engine,
        USER,
        grip,
        VariableForm(
            label="Prise",
            var_type="enum",
            scope="set",
            values=tuple(ValueInput(value.label, value.key, value.key == neutral) for value in keys),
        ),
    )
    return {
        "grip": grip,
        "tempo": variables.create(
            engine, USER, VariableForm(label="Tempo", var_type="decimal", scope="set", unit="s", scale="1")
        ),
        "seat": variables.create(engine, USER, VariableForm(label="Siège", var_type="int", scope="setting")),
        "remark": variables.create(
            engine, USER, VariableForm(label="Remarque", var_type="text", scope="set")
        ),
        "old": variables.create(engine, USER, VariableForm(label="Ancienne", var_type="bool", scope="set")),
    }


def _catalog(engine: Engine, ids: dict[str, int]) -> int:
    """The custom exercise (fields of every variable) and the archived catalog rows."""
    press = exercises.create(
        engine, USER, ExerciseForm(name="Presse « test »; maison", category="strength", location="both")
    )
    for key in ("grip", "tempo", "seat", "remark"):
        exercises.add_field(engine, USER, press, variable_id=ids[key])
    exercises.add_alias(engine, USER, press, 'presse "maison"')
    variables.set_archived(engine, USER, ids["old"], NOW)
    archived = exercises.create(
        engine, USER, ExerciseForm(name="Ancien", category="cardio", location="gym", energy_method="per_km")
    )
    exercises.create(
        engine,
        USER,
        ExerciseForm(name="Vélo énergie", category="cardio", location="home", energy_method="met", met="8"),
    )
    exercises.set_archived(engine, USER, archived, NOW)
    template = templates.create(engine, USER, TemplateForm(name="Essai", location="gym"))
    templates.add_slot(engine, USER, template, kind="exercise", exercise_id=press)
    removed = templates.add_slot(engine, USER, template, kind="menu", exercise_id=press, label="Tirage")
    templates.remove_slot(engine, USER, template, removed, NOW)
    templates.set_archived(engine, USER, template, NOW)
    return press


def _session(connection: sa.Connection, day: int, *, location: str = "gym") -> int:
    started = NOW - timedelta(days=day)
    return queries.insert_session(
        connection,
        USER,
        local_date=started.date().isoformat(),
        time_zone="Europe/Brussels",
        started_at=to_text(started),
        location=location,
        template_id=None,
    )


def _history(engine: Engine, press: int, ids: dict[str, int]) -> None:
    grip_key = variables.get_detail(engine, USER, ids["grip"]).draft.enum_values[0].key
    with engine.begin() as connection:
        closed = _session(connection, 3)
        row = queries.insert_session_exercise(connection, closed, press, None)
        queries.upsert_settings(connection, row, {ids["seat"]: 4})
        for number in range(3):
            core = {"reps": 8 + number, "weight": 62500 + number * 2500}
            set_id = queries.insert_set(
                connection, row, set_type="work", core=core, completed_at=to_text(NOW - timedelta(days=3))
            )
            queries.insert_set_values(
                connection, set_id, {ids["grip"]: grip_key, ids["tempo"]: 25, ids["remark"]: QUOTED_NOTE}
            )
        queries.soft_delete_set(connection, set_id, to_text(NOW - timedelta(days=2)))
        queries.close_session(connection, closed, to_text(NOW - timedelta(days=3, hours=-1)))
        connection.execute(
            sa.update(schema.session)
            .where(schema.session.c.id == closed)
            .values(notes=QUOTED_NOTE, measured_kcal=650, source="device")
        )
        deleted = _session(connection, 2, location="home")
        queries.insert_session_exercise(connection, deleted, press, None)
        queries.close_session(connection, deleted, to_text(NOW - timedelta(days=2)))
        queries.soft_delete_session(connection, deleted, to_text(NOW - timedelta(days=1)))
        _session(connection, 0)
        live = rm.insert_measured(
            connection, USER, press, n=1, weight_g=100000, measured_on="2026-10-01", created_at=to_text(NOW)
        )
        gone = rm.insert_measured(
            connection, USER, press, n=3, weight_g=90000, measured_on="2026-10-02", created_at=to_text(NOW)
        )
        rm.soft_delete_measured(connection, gone, to_text(NOW))
        del live


def _past_session(engine: Engine, press: int, ids: dict[str, int]) -> None:
    """A session logged after the fact (L7): from a live template, closed at creation with a
    distinct end, two sets completed at its start, one setting."""
    template = templates.create(engine, USER, TemplateForm(name="Passée", location="gym"))
    templates.add_slot(engine, USER, template, kind="exercise", exercise_id=press)
    session_id = sessions.start_past(
        engine, USER, template, "gym", "2026-11-02", "18:00", "19:15", NOW, ZoneInfo("Europe/Brussels")
    )
    row = sessions.show(engine, USER, session_id, past=True).current.row_id
    for reps in ("8", "9"):
        sessions.confirm_set(
            engine,
            USER,
            session_id,
            row,
            "work",
            {"reps": reps, "weight": "60", f"var_{ids['seat']}": "4"},
            NOW,
            past=True,
        )


def _devices(engine: Engine) -> None:
    code = devices.add_device(engine, "iPhone", NOW).code
    devices.pair(engine, code, NOW)
    devices.add_device(engine, "Ancien", NOW)
    devices.revoke_device(engine, "Ancien", NOW)


def _goals(engine: Engine, press: int) -> None:
    today = "2026-11-03"
    goals.create(engine, USER, "body.weight", GoalForm(target="85", deadline="2027-06-30"), today, NOW)
    lift = GoalForm(target="100", exercise_id=press, name='Développé; "100"')
    reached = goals.create(engine, USER, "performance.e1rm", lift, today, NOW)
    goals.set_status(engine, USER, reached, "reached", NOW)
    gone = goals.create(engine, USER, "body.body_fat", GoalForm(target="20,5"), today, NOW)
    goals.delete(engine, USER, gone, NOW)


def _body(engine: Engine) -> None:
    """Live body measurements (with and without provenance, with a note) and a soft-deleted one."""
    today = "2026-11-03"
    forms = [
        ("body.weight", MeasurementForm("99,4", today, "scale", "high")),
        ("body.body_fat", MeasurementForm("31", today)),
        ("body.waist", MeasurementForm("95,5", today, "tape", note="Après le repas")),
        ("body.weight", MeasurementForm("98,0", today)),
    ]
    ids = [body.create(engine, USER, key, form, today, NOW) for key, form in forms]
    body.delete(engine, USER, ids[-1], NOW)


def _foods(engine: Engine) -> None:
    """A food with every nutrient, aliases and portions; one with unknown nutrients; an archived one."""
    full = FoodForm(
        'Lentilles vertes; "cuites"',
        "cooked",
        "medium",
        {
            "energy": "116",
            "protein": "8,9",
            "carbohydrate": "20,1",
            "sugars": "1,8",
            "fat": "0,4",
            "saturated_fat": "0,1",
            "fibre": "7,9",
            "salt": "0,01",
        },
    )
    lentils = foods.create(engine, USER, full, NOW)
    foods.add_alias(engine, USER, lentils, "lentilles")
    foods.add_alias(engine, USER, lentils, "pdt\nsuite")
    foods.add_portion(engine, USER, lentils, "un bol", "200")
    removed = foods.add_portion(engine, USER, lentils, "une louche", "80")
    foods.remove_portion(engine, USER, lentils, removed, NOW)
    foods.create(engine, USER, FoodForm("Pain", "as_sold", None, {"energy": "265"}), NOW)
    old = foods.create(engine, USER, FoodForm("Ancien aliment", "raw", None, {"energy": "100"}), NOW)
    foods.set_archived(engine, USER, old, NOW)
    _food_log(engine, lentils)
    _ciqual_food_and_copy(engine)
    _plans_and_exclusions(engine, lentils)


def _food_log(engine: Engine, lentils: int) -> None:
    """A recipe (two live ingredients, a removed one, a cooked weight), entries (grams with a
    portion, a recipe in servings, a removed one, one of a food archived since), three quick entries
    (every nutrient and a label, energy only, a removed one) and two food days."""
    pain = next(f.id for f in foods.list_foods(engine, USER) if f.name == "Pain")
    spare = foods.create(engine, USER, FoodForm("Sel de table", "as_sold", None, {"energy": "1"}), NOW)
    stale = foods.create(engine, USER, FoodForm("Biscuit", "as_sold", None, {"energy": "450"}), NOW)
    recipe = recipes.create(engine, USER, RecipeForm("Bolognaise maison", "4", "900"), NOW)
    recipes.add_item(engine, USER, recipe, lentils, "300")
    recipes.add_item(engine, USER, recipe, pain, "100")
    recipes.remove_item(engine, USER, recipe, recipes.add_item(engine, USER, recipe, spare, "20"), NOW)
    egg = foods.create(engine, USER, FoodForm("Oeuf dur", "cooked", None, {"energy": "140"}), NOW)
    egg_portion = foods.add_portion(engine, USER, egg, "un œuf", "50")
    recipes.add_item(
        engine, USER, recipe, egg, None, portion_id=egg_portion, raw_count="2"
    )  # 2 portions of 50 g
    day = today = date(2026, 11, 3)
    bowl = next(p.id for p in foods.get_detail(engine, USER, lentils).portions)
    inputs = [
        EntryInput("lunch", lentils, portion_id=bowl),
        EntryInput("lunch", lentils, portion_id=bowl, count="1,5"),  # 300 g
        EntryInput("dinner", recipe, servings="1", precision="weighed"),
        EntryInput("snack", pain, grams="40"),
        EntryInput("breakfast", stale, grams="30"),
    ]
    ids = food_log.add_entries(engine, USER, day, inputs, NOW, today)
    food_log.delete_entry(engine, USER, ids[3], NOW)
    foods.set_archived(engine, USER, stale, NOW)
    every = dict.fromkeys(("protein", "carbohydrate", "sugars", "fat", "saturated_fat", "fibre", "salt"), "5")
    food_log.add_quick(
        engine, USER, day, QuickInput("lunch", "Resto; midi", {"energy": "850", **every}), NOW, today
    )
    food_log.add_quick(engine, USER, day, QuickInput("dinner", None, {"energy": "600"}), NOW, today)
    pizza = macro_sets.create(
        engine, USER, MacroSetForm("Pizza 4 fromages", {"energy": "1100", **every}), NOW
    )
    old = macro_sets.create(engine, USER, MacroSetForm("Ancien plat", {"energy": "700"}), NOW)
    macro_sets.set_archived(engine, USER, old, NOW)
    food_log.log_set(engine, USER, day, pizza, "dinner", "1,5", NOW, today)
    gone = food_log.add_quick(engine, USER, day, QuickInput("snack", None, {"energy": "200"}), NOW, today)
    food_log.delete_quick(engine, USER, gone, NOW)
    food_log.set_complete(engine, USER, day, True, NOW, today)
    food_log.set_complete(engine, USER, date(2026, 11, 2), True, NOW, today)
    food_log.set_complete(engine, USER, date(2026, 11, 2), False, NOW, today)


def _plans_and_exclusions(engine: Engine, lentils: int) -> None:
    """A closed plan and an open-ended one with every target, a soft-deleted plan; a refused food,
    a limited term and a soft-deleted exclusion."""
    every = {
        "energy": "2200",
        "protein": "120",
        "carbohydrate": "250",
        "sugars": "50",
        "fat": "70",
        "saturated_fat": "20",
        "fibre": "30",
        "salt": "6",
    }
    plans.create(engine, USER, PlanForm('Sèche; "été"', "2026-09-01", "2026-10-31", every), NOW)
    plans.create(engine, USER, PlanForm(None, "2026-11-01", None, every), NOW)
    gone = plans.create(engine, USER, PlanForm("Ancien", "2026-01-01", "2026-02-01", {"energy": "2000"}), NOW)
    plans.delete(engine, USER, gone, NOW)
    exclusions.create(engine, USER, ExclusionForm(food_id=lentils, kind="refused"), NOW)
    exclusions.create(engine, USER, ExclusionForm(term="porc", kind="limited"), NOW)
    removed = exclusions.create(engine, USER, ExclusionForm(term="arachide", kind="refused"), NOW)
    exclusions.delete(engine, USER, removed.id, NOW)


def _ciqual_food_and_copy(engine: Engine) -> None:
    """A CIQUAL food with a portion and a personal copy of it (the `copied_from_id` link)."""
    item = CiqualFood("20502", "Pois chiches, cuits", Nutrients.from_mapping({"energy": 139, "fat": 2600}))
    with engine.begin() as connection:
        food_queries.insert_ciqual(connection, USER, [item], to_text(NOW))
        original = connection.execute(sa.select(schema.food.c.id).where(schema.food.c.ciqual_code == "20502"))
        original_id = int(original.scalar_one())
    foods.add_portion(engine, USER, original_id, "une louche", "120")
    form = FoodForm("Mes pois chiches", "cooked", None, {"energy": "140"})
    foods.create_copy(engine, USER, original_id, form, NOW)


def _raw_inputs(engine: Engine) -> None:
    """Three raw inputs: a committed one (its entry on 1 November), a failed one and a discarded one."""
    day = date(2026, 11, 1)
    form = meal_text.CaptureForm("40 g de pain", day.isoformat(), "snack")
    answer = '{"items": [{"name": "pain", "quantity": 40, "unit": "g"}]}'
    committed = meal_text.submit(engine, FakeLlm(answer), USER, form, NOW, date(2026, 11, 3))
    item = CommitItem("0", None)
    pain = next(f.id for f in foods.list_foods(engine, USER) if f.name == "Pain")
    body_ = CommitBody(day.isoformat(), "snack", (replace(item, food_id=pain, grams="40"),))
    meal_text.commit(engine, USER, committed, body_, NOW, date(2026, 11, 3))
    failed = FakeLlm(LlmError("ai_timeout", "provider_timeout"))
    meal_text.submit(engine, failed, USER, form, NOW, date(2026, 11, 3))
    dropped = meal_text.submit(engine, FakeLlm(answer), USER, form, NOW, date(2026, 11, 3))
    meal_text.discard(engine, USER, dropped, NOW)


def _session_reports(engine: Engine) -> None:
    """Two session reports: a committed one (a closed session on 20 October) and a failed one."""
    form = session_text.ReportForm("développé couché 1 fois 8 à 60 kg", "2026-10-20")
    today = date(2026, 11, 3)
    committed = session_text.submit(engine, FakeLlm(), USER, form, NOW, today)
    press = next(
        e.id for e in exercises.list_exercises(engine, USER) if e.draft.name.startswith("Développé couché")
    )
    sets = (SetPick("0.0", "work", {"reps": "8", "weight": "60"}),)
    body = ReportCommitBody("new", "2026-10-20", "gym", (ExercisePick("0", press, False, sets),))
    session_text.commit(engine, USER, committed, body, NOW, today, ZoneInfo("Europe/Brussels"))
    session_text.submit(engine, FakeLlm(LlmError("ai_timeout", "provider_timeout")), USER, form, NOW, today)


def _optional_columns(engine: Engine, press: int) -> None:
    """Set the columns that no service flow above reaches (D-191: every exported column holds a
    value in the dump): defaults of fields, a template link, a note, a text setting, endurance
    quantities and a minimum distance. Direct writes, within each column's constraints."""
    text_setting = variables.create(
        engine, USER, VariableForm(label="Repère", var_type="text", scope="setting")
    )
    with engine.begin() as connection:
        fields = {
            row.variable_id: row.id
            for row in connection.execute(
                sa.select(schema.exercise_field).where(schema.exercise_field.c.exercise_id == press)
            )
            if row.variable_id is not None
        }
        seat = connection.execute(
            sa.select(schema.variable.c.id).where(schema.variable.c.label == "Siège")
        ).scalar_one()
        remark = connection.execute(
            sa.select(schema.variable.c.id).where(schema.variable.c.label == "Remarque")
        ).scalar_one()
        fields_table = schema.exercise_field
        connection.execute(
            sa.update(fields_table).where(fields_table.c.id == fields[seat]).values(default_int=4)
        )
        connection.execute(
            sa.update(fields_table).where(fields_table.c.id == fields[remark]).values(default_text="RAS")
        )
        slot = connection.execute(
            sa.select(schema.template_slot.c.id)
            .where(schema.template_slot.c.exercise_id == press)
            .order_by(schema.template_slot.c.id)
        ).first()
        assert slot is not None
        connection.execute(
            sa.update(schema.template_slot)
            .where(schema.template_slot.c.id == slot.id)
            .values(target_distance_m=5000)
        )
        template_id = connection.execute(
            sa.select(schema.template_slot.c.template_id).where(schema.template_slot.c.id == slot.id)
        ).scalar_one()
        session_id = connection.execute(
            sa.select(schema.session.c.id).where(schema.session.c.notes.is_not(None))
        ).scalar_one()
        connection.execute(
            sa.update(schema.session).where(schema.session.c.id == session_id).values(template_id=template_id)
        )
        row = connection.execute(
            sa.select(schema.session_exercise.c.id).where(schema.session_exercise.c.session_id == session_id)
        ).scalar_one()
        connection.execute(
            sa.update(schema.session_exercise)
            .where(schema.session_exercise.c.id == row)
            .values(template_slot_id=slot.id, notes="Genou « sensible »")
        )
        connection.execute(
            sa.insert(schema.exercise_setting).values(
                session_exercise_id=row, variable_id=text_setting, value_text="cran 3"
            )
        )
        first_set = connection.execute(
            sa.select(schema.set_entry.c.id)
            .where(schema.set_entry.c.session_exercise_id == row)
            .order_by(schema.set_entry.c.id)
        ).first()
        assert first_set is not None
        first_set = first_set[0]
        connection.execute(
            sa.update(schema.set_entry)
            .where(schema.set_entry.c.id == first_set)
            .values(duration_s=600, distance_m=2000)
        )
        connection.execute(
            sa.update(schema.goal).where(schema.goal.c.exercise_id == press).values(min_distance_m=1000)
        )


AIPORT_KEY_SENTINEL = "sk-aiport-sentinel-0123456789"
"""The stored aiport key of the populated database: it must appear in no export."""


def _aiport(engine: Engine) -> None:
    form = AiportForm("http://aiport.test:8080", "fast", "90", "stt-fr", "fr", "replace", AIPORT_KEY_SENTINEL)
    AiportRuntime(engine, None, None).save(USER, form, NOW)


def populate(engine: Engine) -> None:
    """Write the rows described in the module docstring into a migrated, empty database."""
    build_catalog(engine)
    ids = _variables(engine)
    press = _catalog(engine, ids)
    _history(engine, press, ids)
    _past_session(engine, press, ids)
    progress.set_formula(engine, USER, "brzycki")
    _goals(engine, press)
    _body(engine)
    _foods(engine)
    _raw_inputs(engine)
    _session_reports(engine)
    profile.save_profile(engine, USER, ProfileForm("175,5", "1979-03-12", "male", "1,35"), "2026-11-03")
    _devices(engine)
    _aiport(engine)
    _optional_columns(engine, press)
