"""U1 (D-200, D-201): the thousands separator through the public entry points. Forms accept a number
with or without a separator and store the same integer; pages show U+202F in numbers of four or more
digits; the exports and the CLI stay machine-readable."""

from __future__ import annotations

import ast
import io
import re
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from support.populated import populate

from upkeep import cli
from upkeep.cli import main
from upkeep.services import foods, nutrition_plans, sessions, templates
from upkeep.services.foods import FoodForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import schema

PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)  # the TestClient clock
DAY = date(2026, 11, 3).isoformat()
NNBSP = "\u202f"
NBSP = "\u00a0"
SEPARATORS = ["\u0020", NBSP, NNBSP, ""]  # "" is the plain form
FORBIDDEN = (NNBSP.encode(), NBSP.encode())


def _ids(separator: str) -> str:
    return {"": "plain", " ": "space", NBSP: "nbsp", NNBSP: "nnbsp"}[separator]


separators = pytest.mark.parametrize("separator", SEPARATORS, ids=_ids)


def count(engine: Engine, table: sa.Table) -> int:
    with engine.connect() as connection:
        return connection.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()


def lentils(engine: Engine) -> int:
    return foods.create(engine, USER, FoodForm("Lentilles", "cooked", None, {"energy": "116"}), NOW)


def input_value(html: str, input_id: str) -> str:
    match = re.search(rf'<input[^>]*id="{input_id}"[^>]*>', html)
    assert match is not None, input_id
    value = re.search(r'value="([^"]*)"', match.group())
    assert value is not None, match.group()
    return value.group(1)


def visible_text(html: str) -> str:
    """The text nodes of a page: tags (so attributes), scripts and styles removed."""
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)
    return re.sub(r"<[^>]*>", " ", html)


# --- inputs: the same integer with or without a separator


@separators
def test_a_plan_energy_target_is_stored_the_same(
    client: TestClient, migrated_engine: Engine, separator: str
) -> None:
    energy = f"2{separator}200"
    response = client.post("/plans", json={"start": DAY, "energy": energy}, headers=HTMX)
    assert response.status_code == 204, response.text
    with migrated_engine.connect() as connection:
        rows = connection.execute(sa.select(schema.nutrition_plan)).all()
    assert len(rows) == 1
    assert 2200 in tuple(rows[0])


@separators
def test_a_food_log_entry_in_grams_is_stored_the_same(
    client: TestClient, migrated_engine: Engine, separator: str
) -> None:
    food_id = lentils(migrated_engine)
    body = {"meal": "lunch", "food_id": food_id, "grams": f"1{separator}250", "precision": "weighed"}
    response = client.post(f"/nutrition/{DAY}/entrees", json=body, headers=HTMX)
    assert response.status_code == 200, response.text
    with migrated_engine.connect() as connection:
        grams = connection.execute(sa.select(schema.food_entry.c.grams)).scalars().all()
    assert grams == [1250]
    assert f"1{NNBSP}250" in response.text


@separators
def test_a_session_set_weight_is_stored_the_same(
    client: TestClient, migrated_engine: Engine, separator: str
) -> None:
    build_catalog(migrated_engine)
    template = next(
        t.id for t in templates.list_templates(migrated_engine, USER) if t.draft.name.startswith("Salle A")
    )
    started = client.post("/seances", json={"template_id": str(template), "location": "gym"}, headers=HTMX)
    session_id = int(started.headers["HX-Redirect"].split("#")[0].rsplit("/", 1)[1])
    view = sessions.show(migrated_engine, USER, session_id)
    row = next(i for i, card in view.cards.items() if card.exercise.name == "Squat au rack (barre)")
    body = {"session_exercise_id": str(row), "type": "work", "reps": "5", "weight": f"1{separator}250"}
    response = client.post(f"/seances/{session_id}/series", json=body, headers=HTMX)
    assert response.status_code == 200
    with migrated_engine.connect() as connection:
        values = connection.execute(sa.select(schema.set_value.c.value_int)).scalars().all()
    # either stored (1 250 kg) or refused as out of range, identically for every separator
    assert sorted(values) in ([5, 1_250_000], [])
    plain = client.post(f"/seances/{session_id}/series", json={**body, "weight": "1250"}, headers=HTMX)
    assert (response.status_code, "aria-invalid" in response.text) == (
        plain.status_code,
        "aria-invalid" in plain.text,
    )


@separators
def test_measured_kcal_is_stored_the_same_and_the_field_has_room(
    client: TestClient, migrated_engine: Engine, separator: str
) -> None:
    build_catalog(migrated_engine)
    started = client.post("/seances", json={"template_id": "", "location": "gym"}, headers=HTMX)
    session_id = int(started.headers["HX-Redirect"].split("#")[0].rsplit("/", 1)[1])
    answer = client.patch(
        f"/seances/{session_id}/energie", json={"measured_kcal": f"5{separator}000"}, headers=HTMX
    )
    assert answer.status_code == 200, answer.text
    with migrated_engine.connect() as connection:
        stored = connection.execute(sa.select(schema.session.c.measured_kcal)).scalar_one()
    assert stored == 5000
    tag = re.search(r'<input[^>]*id="energie-kcal"[^>]*>', answer.text)
    assert tag is not None and "pattern" not in tag.group()
    assert int(re.search(r'maxlength="(\d+)"', tag.group()).group(1)) >= len(f"5{NNBSP}000")  # type: ignore[union-attr]


def test_measured_kcal_prefill_is_grouped(client: TestClient, migrated_engine: Engine) -> None:
    build_catalog(migrated_engine)
    started = client.post("/seances", json={"template_id": "", "location": "gym"}, headers=HTMX)
    session_id = int(started.headers["HX-Redirect"].split("#")[0].rsplit("/", 1)[1])
    answer = client.patch(f"/seances/{session_id}/energie", json={"measured_kcal": "5000"}, headers=HTMX)
    assert input_value(answer.text, "energie-kcal") == f"5{NNBSP}000"


def test_a_bad_grouping_is_refused_with_the_field_error_and_writes_nothing(
    client: TestClient, migrated_engine: Engine
) -> None:
    for bad in ("12 34", "1 2345", "1  000"):
        response = client.post("/plans", json={"start": DAY, "energy": bad}, headers=HTMX)
        assert response.status_code == 200 and 'aria-invalid="true"' in response.text, bad
    assert count(migrated_engine, schema.nutrition_plan) == 0


def test_a_body_weight_with_a_separator_is_read_not_refused_as_a_format(
    client: TestClient, migrated_engine: Engine
) -> None:
    refused = client.post(
        "/corps/mesures",
        json={"measured_on": DAY, "metric_key": "body.weight", "value": "1 000"},
        headers=HTMX,
    )
    again = client.post(
        "/corps/mesures",
        json={"measured_on": DAY, "metric_key": "body.weight", "value": "1000"},
        headers=HTMX,
    )
    assert refused.status_code == again.status_code == 200
    assert "entre 20 et 400" in refused.text and "entre 20 et 400" in again.text  # a range, not a format
    bad = client.post(
        "/corps/mesures",
        json={"measured_on": DAY, "metric_key": "body.weight", "value": "1 00"},
        headers=HTMX,
    )
    assert "entre 20 et 400" not in bad.text
    ok = client.post(
        "/corps/mesures",
        json={"measured_on": DAY, "metric_key": "body.weight", "value": "99,4"},
        headers=HTMX,
    )
    assert ok.status_code == 204


# --- steppers return the value grouped


def test_the_food_log_stepper_crosses_999_and_writes_nothing(
    client: TestClient, migrated_engine: Engine
) -> None:
    food_id = lentils(migrated_engine)
    base = f"/nutrition/{DAY}/saisie?repas=lunch&aliment={food_id}"
    up = client.get(base + "&grammes=995&pas=grams:up", headers=HTMX).text
    assert input_value(up, "saisie-lunch-grammes") == f"1{NNBSP}000"
    down = client.get(base + f"&grammes=1{NNBSP}010&pas=grams:down", headers=HTMX).text
    assert f'value="1{NNBSP}000"' in down
    pasted = client.get(base + f"&grammes=1{NBSP}250&pas=grams:up", headers=HTMX).text
    assert f'value="1{NNBSP}260"' in pasted
    assert count(migrated_engine, schema.food_entry) == 0


def test_the_session_stepper_groups_the_result(client: TestClient, migrated_engine: Engine) -> None:
    build_catalog(migrated_engine)
    template = next(
        t.id for t in templates.list_templates(migrated_engine, USER) if t.draft.name.startswith("Salle A")
    )
    started = client.post("/seances", json={"template_id": str(template), "location": "gym"}, headers=HTMX)
    session_id = int(started.headers["HX-Redirect"].split("#")[0].rsplit("/", 1)[1])
    view = sessions.show(migrated_engine, USER, session_id)
    row = next(i for i, card in view.cards.items() if card.exercise.name == "Squat au rack (barre)")
    html = client.get(
        f"/seances/{session_id}/exercices/{row}/serie",
        params={"type": "work", "reps": "999", "weight": "60", "pas": "reps:up"},
        headers=HTMX,
    ).text
    assert f'id="exercice-{row}-reps"' in html
    assert input_value(html, f"exercice-{row}-reps") == f"1{NNBSP}000"


# --- pages show grouped numbers, never in an id


def test_the_food_log_day_and_plan_pages_show_grouped_numbers(
    client: TestClient, migrated_engine: Engine
) -> None:
    food_id = lentils(migrated_engine)
    nutrition_plans.create(migrated_engine, USER, PlanForm(None, "2026-10-25", None, {"energy": "2200"}), NOW)
    client.post(
        f"/nutrition/{DAY}/entrees",
        json={"meal": "lunch", "food_id": food_id, "grams": "1250", "precision": "weighed"},
        headers=HTMX,
    )
    day = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    assert f"1{NNBSP}250" in day and f"2{NNBSP}200" in day
    plans = client.get("/plans", headers=PAGE).text
    assert f"2{NNBSP}200{NBSP}kcal" in plans
    for html in (day, plans):
        text = visible_text(html)
        assert not re.search(r"(?<![\d\u202f/])\d{4,}(?![\d/])", text.replace("2026", "")), text[:0]
        assert re.search(r'href="[^"]*[\u202f\u00a0]', html) is None
        assert re.search(r'(id|hx-[a-z]+)="[^"]*[\u202f\u00a0][^"]*"', html) is None


def test_ids_stay_plain_in_urls(client: TestClient, migrated_engine: Engine) -> None:
    for number in range(1, 6):
        nutrition_plans.create(
            migrated_engine,
            USER,
            PlanForm(None, f"2025-0{number}-01", f"2025-0{number}-02", {"energy": "2200"}),
            NOW,
        )
    with migrated_engine.begin() as connection:
        connection.execute(sa.text("UPDATE nutrition_plan SET id = id + 1000"))
    html = client.get("/plans", headers=PAGE).text
    assert re.search(r'href="/plans/10\d\d"', html), html[:300]
    assert re.search(r'href="/plans/1[\u202f\u00a0 ]', html) is None


# --- exports and the CLI stay machine-readable


@pytest.fixture
def populated_config(settings_file: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    assert main(["migrate", "--config", str(settings_file)]) == 0
    from upkeep.config import load_settings
    from upkeep.storage import db

    engine = db.create_engine(load_settings(settings_file).database_path)
    try:
        populate(engine)
        nutrition_plans.create(engine, USER, PlanForm("Grand", "2030-01-01", None, {"energy": "9876"}), NOW)
    finally:
        engine.dispose()
    return str(settings_file)


def test_the_json_export_has_plain_integers(
    populated_config: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "out.json"
    assert main(["export", str(target), "--config", populated_config]) == 0
    data = target.read_bytes()
    assert b"9876" in data
    assert all(mark not in data for mark in FORBIDDEN)
    out = capsys.readouterr()
    assert all(mark.decode() not in out.out + out.err for mark in FORBIDDEN)


def test_the_csv_export_has_plain_digits(populated_config: str, tmp_path: Path) -> None:
    target = tmp_path / "out.zip"
    assert main(["export", str(target), "--format", "csv", "--config", populated_config]) == 0
    with zipfile.ZipFile(target) as archive:
        contents = {name: archive.read(name) for name in archive.namelist()}
    assert b"9876" in contents["nutrition_plan.csv"]
    for name, data in contents.items():
        assert all(mark not in data for mark in FORBIDDEN), name


@pytest.mark.parametrize("kind", ["json", "csv"])
def test_the_web_export_download_has_no_separator(
    client: TestClient, migrated_engine: Engine, kind: str
) -> None:
    populate(migrated_engine)
    nutrition_plans.create(
        migrated_engine, USER, PlanForm("Grand", "2030-01-01", None, {"energy": "9876"}), NOW
    )
    response = client.get(f"/api/export?format={kind}", headers=PAGE)
    assert response.status_code == 200
    if kind == "json":
        assert b"9876" in response.content and all(mark not in response.content for mark in FORBIDDEN)
    else:
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            for name in archive.namelist():
                assert all(mark not in archive.read(name) for mark in FORBIDDEN), name


def test_cli_output_has_no_separator(
    populated_config: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for argv in (["export", str(tmp_path / "e.json")], ["backup"]):
        assert main([*argv, "--config", populated_config]) == 0
    assert main(["device", "list", "--config", populated_config]) == 0
    seen = capsys.readouterr()
    assert all(mark.decode() not in seen.out + seen.err for mark in FORBIDDEN)


def test_the_cli_does_not_import_the_web_layer_or_the_grouping() -> None:
    tree = ast.parse(Path(cli.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imported.add(module)
            imported.update(f"{module}.{alias.name}" for alias in node.names)
    for name in (
        "upkeep.web.display",
        "upkeep.web.locale",
        "upkeep.domain.units",
        "upkeep.domain.units.grouped",
    ):
        assert name not in imported
