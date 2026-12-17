"""Roadmap N3 « Done when », end to end through the TestClient on a paired device (D-140 to D-146):
the lentil bowl in two requests with the totals in place, a quarter of a recipe with each nutrient
rounded once and D-141 / D-122 for edits, a soft-deleted entry and an archived food in past days."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.domain import metrics
from upkeep.services import export, food_log, foods
from upkeep.services.foods import FoodForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text

PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)  # the client's clock
TODAY = date(2026, 11, 3)
DAY = TODAY.isoformat()
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()
KCAL = "\N{NO-BREAK SPACE}kcal"


def half_up(value: Fraction) -> int:
    return int(value + Fraction(1, 2)) if value >= 0 else -int(-value + Fraction(1, 2))


def foods_offered(client: TestClient) -> list[str]:
    """Names offered by the add panel for « lentille » (the rows of the results)."""
    text = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q=lentille", headers=HTMX).text
    return re.findall(r"Lentilles vertes, cuites", text)


def post(client: TestClient, path: str, body: dict[str, object]) -> object:
    return client.post(path, json=body, headers=HTMX)


def test_the_lentil_bowl_is_logged_with_one_request_and_the_totals_change_in_place(
    client: TestClient, migrated_engine: Engine
) -> None:
    food = foods.create(
        migrated_engine, USER, FoodForm("Lentilles vertes, cuites", "cooked", None, {"energy": "116"}), NOW
    )
    portion = foods.add_portion(migrated_engine, USER, food, "un bol", "200")
    day = client.get("/nutrition", headers=PAGE)
    assert f"0{KCAL}" in day.text
    # tap 1: « Ajouter » on Déjeuner opens the panel with the portion chip, no keyboard needed
    panel = client.get(f"/nutrition/{DAY}/ajout?repas=lunch", headers=HTMX)
    assert panel.status_code == 200
    results = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q=lentille", headers=HTMX)
    assert f'name="portion_id" value="{portion}"' in results.text
    # tap 2: the chip
    logged = post(
        client, f"/nutrition/{DAY}/entrees", {"meal": "lunch", "food_id": food, "portion_id": str(portion)}
    )
    assert logged.status_code == 200
    assert "un bol" in logged.text and "200\N{NO-BREAK SPACE}g" in logged.text
    assert f"232{KCAL}" in logged.text and 'id="jour-panneaux"' in logged.text
    with migrated_engine.connect() as connection:
        row = connection.execute(sa.select(schema.food_entry)).one()
    assert (row.grams, row.portion_id, row.precision, row.meal, row.local_date) == (
        200,
        portion,
        "estimated",
        "lunch",
        DAY,
    )


def test_a_quarter_of_a_recipe_and_the_edit_rules(client: TestClient, migrated_engine: Engine) -> None:
    per_100 = {
        "beef": ("Boeuf haché", {"energy": "250", "protein": "17,2", "fat": "19,5", "salt": "0,15"}, 500),
        "tomato": ("Tomate", {"energy": "18", "protein": "0,9", "carbohydrate": "3,9", "sugars": "2,6"}, 400),
        "onion": ("Oignon", {"energy": "40", "protein": "1,1", "carbohydrate": "9,3", "fibre": "1,7"}, 100),
        "pasta": (
            "Pâtes sèches",
            {"energy": "356", "protein": "12", "carbohydrate": "72,5", "salt": "0,01"},
            250,
        ),
    }
    ids: dict[str, int] = {}
    for key, (name, nutrients, _) in per_100.items():
        ids[key] = foods.create(migrated_engine, USER, FoodForm(name, "raw", None, nutrients), NOW)
    created = post(client, "/recettes", {"name": "Bolognaise maison", "servings": "4", "cooked_grams": ""})
    recipe = int(created.headers["hx-redirect"].rsplit("/", 1)[1])
    for key, (_, _, grams) in per_100.items():
        assert (
            post(
                client, f"/recettes/{recipe}/ingredients", {"food_id": ids[key], "grams": str(grams)}
            ).status_code
            == 200
        )
    assert (
        post(
            client, f"/nutrition/{YESTERDAY}/entrees", {"meal": "dinner", "food_id": recipe, "servings": "1"}
        ).status_code
        == 200
    )
    stored: dict[str, dict[str, int]] = {}
    with migrated_engine.connect() as connection:
        for key, (_, _, _) in per_100.items():
            row = connection.execute(sa.select(schema.food).where(schema.food.c.id == ids[key])).one()
            stored[key] = {n: getattr(row, n) for n in metrics.NUTRIENTS}

    def expected(grams: dict[str, int], fraction: Fraction) -> dict[str, int]:
        """Independent of the app: the Σ of the parts, one half-up rounding per nutrient."""
        out = {}
        for nutrient in metrics.NUTRIENTS:
            if any(stored[k][nutrient] is None for k in grams):
                known = [k for k in grams if stored[k][nutrient] is not None]
            else:
                known = list(grams)
            out[nutrient] = half_up(
                sum((Fraction(stored[k][nutrient] * grams[k], 100) * fraction for k in known), Fraction(0))
            )
        return out

    base = {key: grams for key, (_, _, grams) in per_100.items()}
    quarter = expected(base, Fraction(1, 4))
    day = food_log.day(migrated_engine, USER, date.fromisoformat(YESTERDAY), TODAY)
    assert {k: day.totals.values[k] for k in metrics.NUTRIENTS} == quarter
    assert day.totals.values["energy"] == half_up(
        Fraction(250 * 500 + 18 * 400 + 40 * 100 + 356 * 250, 100 * 4)
    )
    page = client.get(f"/recettes/{recipe}", headers=PAGE)
    assert f"{quarter['energy']}{KCAL}" in page.text  # « par portion » equals the entry

    # D-141: a recipe edit changes the past day, by a quarter of the new ingredient
    rice = foods.create(migrated_engine, USER, FoodForm("Riz", "raw", None, {"energy": "350"}), NOW)
    post(client, f"/recettes/{recipe}/ingredients", {"food_id": rice, "grams": "200"})
    grown = food_log.day(migrated_engine, USER, date.fromisoformat(YESTERDAY), TODAY).totals.values["energy"]
    assert grown == half_up(Fraction(250 * 500 + 18 * 400 + 40 * 100 + 356 * 250 + 350 * 200, 400))

    # D-122: a portion edit leaves the entry logged in grams unchanged
    ids["bowl_food"] = foods.create(
        migrated_engine, USER, FoodForm("Lentilles", "cooked", None, {"energy": "100"}), NOW
    )
    bowl = foods.add_portion(migrated_engine, USER, ids["bowl_food"], "un bol", "200")
    post(
        client,
        f"/nutrition/{YESTERDAY}/entrees",
        {"meal": "lunch", "food_id": ids["bowl_food"], "portion_id": str(bowl)},
    )
    before = food_log.day(migrated_engine, USER, date.fromisoformat(YESTERDAY), TODAY).totals.values["energy"]
    foods.update_portion(migrated_engine, USER, ids["bowl_food"], bowl, "un bol", "350")
    assert (
        food_log.day(migrated_engine, USER, date.fromisoformat(YESTERDAY), TODAY).totals.values["energy"]
        == before
    )


def test_a_deleted_entry_stays_in_the_database_and_an_archived_food_in_past_days(
    client: TestClient, migrated_engine: Engine
) -> None:
    food = foods.create(
        migrated_engine, USER, FoodForm("Lentilles vertes, cuites", "cooked", None, {"energy": "116"}), NOW
    )
    portion = foods.add_portion(migrated_engine, USER, food, "un bol", "200")
    keep = post(
        client,
        f"/nutrition/{YESTERDAY}/entrees",
        {"meal": "lunch", "food_id": food, "portion_id": str(portion)},
    )
    post(client, f"/nutrition/{DAY}/entrees", {"meal": "lunch", "food_id": food, "portion_id": str(portion)})
    post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "dinner", "food_id": food, "grams": "100", "precision": "weighed"},
    )
    assert keep.status_code == 200
    with migrated_engine.connect() as connection:
        first = (
            connection.execute(
                sa.select(schema.food_entry.c.id)
                .where(schema.food_entry.c.local_date == DAY)
                .order_by(schema.food_entry.c.id)
            )
            .scalars()
            .first()
        )
    gone = client.request("DELETE", f"/nutrition/entrees/{first}", json={}, headers=HTMX)
    assert f"116{KCAL}" in gone.text and f"232{KCAL}" not in gone.text.split('id="jour-panneaux"')[1]
    with migrated_engine.connect() as connection:
        row = connection.execute(sa.select(schema.food_entry).where(schema.food_entry.c.id == first)).one()
    assert row.deleted_at is not None
    exported = export.export(migrated_engine, "json", NOW, "1.0.0").data.decode()
    rows = json.loads(exported)["tables"]["food_entry"]
    assert [r["deleted_at"] is not None for r in rows if r["id"] == first] == [True]
    foods.set_archived(migrated_engine, USER, food, NOW)
    past = client.get(f"/nutrition/{YESTERDAY}", headers=PAGE)
    assert "Lentilles vertes, cuites" in past.text and "Archivé" in past.text and f"232{KCAL}" in past.text
    assert foods_offered(client) == []
    refused = post(
        client, f"/nutrition/{DAY}/entrees", {"meal": "lunch", "food_id": food, "portion_id": str(portion)}
    )
    assert refused.status_code == 200 and TEXT("catalog.error.food_unavailable") in refused.text
