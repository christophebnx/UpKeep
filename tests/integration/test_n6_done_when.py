"""Roadmap N6 « Done when » through the TestClient on a paired device (D-310 to D-316): quantities
by portion count in a recipe's ingredients and in the day log. Grams stay the stored fact, the count
and the portion are kept for display and editing."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any

import httpx
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import energy, food_log, foods, goal_progress, recipes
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
NBSP = "\N{NO-BREAK SPACE}"
KCAL = f"{NBSP}kcal"
EGG = {"energy": "140", "protein": "12"}
BREAD = {"energy": "250", "protein": "9"}


def post(client: TestClient, path: str, body: dict[str, Any]) -> httpx.Response:
    return client.post(path, json=body, headers=HTMX)


def patch(client: TestClient, path: str, body: dict[str, Any]) -> httpx.Response:
    return client.patch(path, json=body, headers=HTMX)


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).replace(NBSP, " ")


def make_food(
    engine: Engine, name: str, nutrients: dict[str, str], portion: tuple[str, str] | None
) -> tuple[int, int | None]:
    food = foods.create(engine, USER, FoodForm(name, "cooked", None, nutrients), NOW)
    return food, (foods.add_portion(engine, USER, food, *portion) if portion else None)


def recipe_with_client(client: TestClient) -> int:
    created = post(client, "/recettes", {"name": "Omelette", "servings": "2", "cooked_grams": ""})
    return int(created.headers["hx-redirect"].rsplit("/", 1)[1])


def item_rows(engine: Engine) -> list[sa.Row[Any]]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.recipe_item).order_by(schema.recipe_item.c.id)))


def entry_rows(engine: Engine) -> list[sa.Row[Any]]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.food_entry).order_by(schema.food_entry.c.id)))


# --- recipe ingredients


def test_two_eggs_by_count_store_100_g_show_the_counted_text_and_switch_to_grams_and_back(
    client: TestClient, migrated_engine: Engine
) -> None:
    egg, portion = make_food(migrated_engine, "Oeuf dur", EGG, ("un œuf", "50"))
    recipe = recipe_with_client(client)
    added = post(
        client, f"/recettes/{recipe}/ingredients", {"food_id": egg, "portion_id": portion, "count": "2"}
    )
    assert added.status_code == 200
    (row,) = item_rows(migrated_engine)
    assert (row.grams, row.portion_id, row.portion_count) == (100, portion, 200)
    assert f"2 \u00d7 un œuf · 100{NBSP}g" in added.text
    # nutrients are those of 100 g of egg, whichever way it was typed
    view = recipes.get(migrated_engine, USER, recipe)
    assert view.whole.values["energy"] == 140 and view.total_grams == 100
    page = client.get(f"/recettes/{recipe}", headers=PAGE).text
    assert f"2 \u00d7 un œuf · 100{NBSP}g" in page and f"140{KCAL}" in flat(page).replace(" kcal", KCAL)
    # switch to grams (edit): portion and count cleared
    changed = patch(client, f"/recettes/{recipe}/ingredients/{row.id}", {"grams": "120"})
    assert changed.status_code == 200
    (row,) = item_rows(migrated_engine)
    assert (row.grams, row.portion_id, row.portion_count) == (120, None, None)
    assert f"120{NBSP}g" in changed.text and "\u00d7 un œuf" not in changed.text
    assert recipes.get(migrated_engine, USER, recipe).whole.values["energy"] == 168
    # and back to the count
    back = patch(client, f"/recettes/{recipe}/ingredients/{row.id}", {"portion_id": portion, "count": "2"})
    assert back.status_code == 200
    (row,) = item_rows(migrated_engine)
    assert (row.grams, row.portion_id, row.portion_count) == (100, portion, 200)
    assert recipes.get(migrated_engine, USER, recipe).whole.values["energy"] == 140
    assert f"2 \u00d7 un œuf · 100{NBSP}g" in back.text


def test_the_ingredient_form_offers_both_modes_when_adding_and_when_editing(
    client: TestClient, migrated_engine: Engine
) -> None:
    egg, portion = make_food(migrated_engine, "Oeuf dur", EGG, ("un œuf", "50"))
    recipe = recipe_with_client(client)
    results = client.get(f"/recettes/{recipe}/ingredients/recherche?q=oeuf", headers=HTMX).text
    assert 'name="grams"' in results and TEXT("food_log.portion_legend") in results
    assert TEXT("food_log.by_weight") in results and f"un œuf · 50{NBSP}g" in results
    assert 'name="count"' not in results  # opens on « Au poids », as before
    counted = client.get(
        f"/recettes/{recipe}/ingredients/saisie?aliment={egg}&portion_id={portion}", headers=HTMX
    )
    assert (
        counted.status_code == 200 and 'name="count"' in counted.text and 'name="grams"' not in counted.text
    )
    assert "Soit 50" in flat(counted.text)
    post(client, f"/recettes/{recipe}/ingredients", {"food_id": egg, "portion_id": portion, "count": "2"})
    (row,) = item_rows(migrated_engine)
    edit = client.get(f"/recettes/{recipe}", headers=PAGE).text
    assert f'id="ingredient-{row.id}-nombre"' in edit  # the edit form opens on the stored count
    assert TEXT("food_log.portion_legend") in edit and TEXT("food_log.by_weight") in edit
    weight = client.get(
        f"/recettes/{recipe}/ingredients/saisie?aliment={egg}&ingredient={row.id}&portion_id=&count=2",
        headers=HTMX,
    ).text
    assert 'name="grams"' in weight and 'name="count"' not in weight


def test_a_refused_ingredient_count_writes_nothing_and_speaks_french(
    client: TestClient, migrated_engine: Engine
) -> None:
    egg, portion = make_food(migrated_engine, "Oeuf dur", EGG, ("un œuf", "50"))
    plain, _ = make_food(migrated_engine, "Sel", {"energy": "0"}, None)
    recipe = recipe_with_client(client)
    for count, message in (
        ("0", TEXT("catalog.error.portion_count_range", max=50)),
        ("50,5", TEXT("catalog.error.portion_count_range", max=50)),
        ("0,125", TEXT("catalog.error.too_many_decimals.count")),
        ("deux", TEXT("catalog.error.not_a_number.count")),
    ):
        response = post(
            client, f"/recettes/{recipe}/ingredients", {"food_id": egg, "portion_id": portion, "count": count}
        )
        assert response.status_code == 200, count
        assert (
            message in response.text
            and "aria-invalid" in response.text
            and f"resultat-{egg}-nombre" in response.text
        )
    forged = post(client, f"/recettes/{recipe}/ingredients", {"food_id": plain, "count": "2"})
    assert TEXT("catalog.error.portion_required") in forged.text
    both = post(
        client,
        f"/recettes/{recipe}/ingredients",
        {"food_id": egg, "portion_id": portion, "count": "2", "grams": "100"},
    )
    assert TEXT("catalog.error.quantity_both") in both.text
    assert item_rows(migrated_engine) == []
    half = post(
        client, f"/recettes/{recipe}/ingredients", {"food_id": egg, "portion_id": portion, "count": "0,5"}
    )
    assert half.status_code == 200
    assert [r.grams for r in item_rows(migrated_engine)] == [25]


def test_an_ingredient_of_a_food_without_portions_keeps_the_grams_form(
    client: TestClient, migrated_engine: Engine
) -> None:
    plain, _ = make_food(migrated_engine, "Sel", {"energy": "0"}, None)
    recipe = recipe_with_client(client)
    results = client.get(f"/recettes/{recipe}/ingredients/recherche?q=sel", headers=HTMX).text
    assert 'name="grams"' in results and 'name="portion_id"' not in results and 'name="count"' not in results
    assert TEXT("food_log.portion_legend") not in results
    assert (
        post(client, f"/recettes/{recipe}/ingredients", {"food_id": plain, "grams": "5"}).status_code == 200
    )
    assert [(r.grams, r.portion_id, r.portion_count) for r in item_rows(migrated_engine)] == [(5, None, None)]


# --- day log


def plan_for_day(client: TestClient) -> None:
    assert client.post("/plans", json={"start": DAY, "energy": "2000"}, headers=HTMX).status_code == 204


def test_three_slices_add_90_g_to_the_meal_the_day_the_plan_energy_and_goals(
    client: TestClient, migrated_engine: Engine
) -> None:
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    plan_for_day(client)
    logged = post(
        client,
        f"/nutrition/{DAY}/entrees",
        {
            "meal": "breakfast",
            "food_id": bread,
            "portion_id": str(slice_),
            "count": "3",
            "precision": "weighed",
        },
    )
    assert logged.status_code == 200
    (row,) = entry_rows(migrated_engine)
    assert (row.grams, row.portion_id, row.portion_count) == (90, slice_, 300)
    kcal = 225  # 90 g at 250 kcal / 100 g
    assert f"3 \u00d7 une tranche · 90{NBSP}g" in logged.text and f"{kcal}{KCAL}" in logged.text
    assert 'id="jour-panneaux"' in logged.text
    panel = flat(logged.text)
    assert "225 / 2 000 kcal" in panel and "Restant : 1 775 kcal" in panel
    totals = food_log.day_totals(migrated_engine, USER, TODAY, TODAY)[TODAY]
    assert totals.amounts.values["energy"] == kcal  # the meal, day and plan panel read the same grams
    assert totals.amounts.values["protein"] == 8100  # 9 g per 100 g: 8,1 g, in milligrams
    day = energy.day_energy(migrated_engine, USER, TODAY)
    assert day.plan_base == 2000
    page = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    assert f"{kcal}" in page and "jour-plan" in page
    # goals: home summary eaten and the plan adherence read the same day total
    home = goal_progress.home_summary(migrated_engine, USER, TODAY)
    assert home.today.eaten.values["energy"] == kcal
    assert home.today.energy.target == day.target and home.today.remaining == (day.target or 0) - kcal


def test_the_count_is_editable_and_half_portions_work(client: TestClient, migrated_engine: Engine) -> None:
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "breakfast", "food_id": bread, "portion_id": str(slice_), "count": "3"},
    )
    (row,) = entry_rows(migrated_engine)
    edited = patch(
        client,
        f"/nutrition/entrees/{row.id}",
        {"meal": "breakfast", "portion_id": str(slice_), "count": "3,5"},
    )
    assert edited.status_code == 200
    (row,) = entry_rows(migrated_engine)
    assert (row.grams, row.portion_count) == (105, 350)
    assert f"3,5 \u00d7 une tranche · 105{NBSP}g" in edited.text
    half = patch(
        client,
        f"/nutrition/entrees/{row.id}",
        {"meal": "breakfast", "portion_id": str(slice_), "count": "0,5"},
    )
    assert half.status_code == 200
    (row,) = entry_rows(migrated_engine)
    assert (row.grams, row.portion_count) == (15, 50)
    form = client.get(
        f"/nutrition/{DAY}/saisie?repas=lunch&entree={row.id}&aliment={bread}", headers=HTMX
    ).text
    assert ('name="count"' in form and re.search(r'name="count"[^>]*value="0,5', form)) or re.search(
        r'value="0,5[0]?"[^>]*name="count"|name="count"[^>]*value="0,50?"', form
    )


def test_the_stepper_rerenders_the_count_without_writing(client: TestClient, migrated_engine: Engine) -> None:
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "breakfast", "food_id": bread, "portion_id": str(slice_), "count": "3"},
    )
    (row,) = entry_rows(migrated_engine)
    step = client.get(
        f"/nutrition/{DAY}/saisie?repas=lunch&entree={row.id}&aliment={bread}&portion_id={slice_}&count=3&pas=count:up",
        headers=HTMX,
    )
    assert step.status_code == 200
    assert re.search(r'value="3,5', step.text) and "Soit 105" in flat(step.text)
    assert [(r.grams, r.portion_count) for r in entry_rows(migrated_engine)] == [(90, 300)]
    # choosing a portion from « Au poids » starts at one
    chosen = client.get(
        f"/nutrition/{DAY}/saisie?repas=lunch&aliment={bread}&portion_id={slice_}", headers=HTMX
    ).text
    assert re.search(r'name="count"[^>]*value="1"|value="1"[^>]*name="count"', chosen)
    assert "Soit 30" in flat(chosen)


def test_a_refused_count_keeps_the_form_and_writes_nothing(
    client: TestClient, migrated_engine: Engine
) -> None:
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    big, large = make_food(migrated_engine, "Riz", BREAD, ("un sac", "200"))
    path = f"/nutrition/{DAY}/entrees"
    for count, message in (
        ("0", TEXT("catalog.error.portion_count_range", max=50)),
        ("50,5", TEXT("catalog.error.portion_count_range", max=50)),
        ("0,125", TEXT("catalog.error.too_many_decimals.count")),
    ):
        response = post(
            client,
            path,
            {
                "meal": "lunch",
                "food_id": bread,
                "portion_id": str(slice_),
                "count": count,
                "precision": "weighed",
            },
        )
        assert response.status_code == 200, count
        assert (
            message in response.text
            and "aria-invalid" in response.text
            and "saisie-lunch-nombre" in response.text
        )
        assert f'value="{count}"' in response.text  # the typed text is kept
    too_big = post(
        client,
        path,
        {"meal": "lunch", "food_id": big, "portion_id": str(large), "count": "30", "precision": "weighed"},
    )
    assert too_big.status_code == 200 and TEXT("catalog.error.entry_too_large", max=5000) in too_big.text
    assert entry_rows(migrated_engine) == []
    assert (
        post(
            client, path, {"meal": "lunch", "food_id": big, "portion_id": str(large), "count": "25"}
        ).status_code
        == 200
    )
    assert [r.grams for r in entry_rows(migrated_engine)] == [5000]


def test_a_food_without_portions_is_grams_only_and_a_recipe_keeps_servings(
    client: TestClient, migrated_engine: Engine
) -> None:
    plain, _ = make_food(migrated_engine, "Sel", {"energy": "0"}, None)
    egg, portion = make_food(migrated_engine, "Oeuf dur", EGG, ("un œuf", "50"))
    form = client.get(f"/nutrition/{DAY}/saisie?repas=lunch&aliment={plain}", headers=HTMX).text
    assert 'name="grams"' in form and 'name="count"' not in form and 'name="portion_id"' not in form
    forged = post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "lunch", "food_id": plain, "count": "2", "precision": "weighed"},
    )
    assert TEXT("catalog.error.portion_required") in forged.text
    recipe = recipe_with_client(client)
    post(client, f"/recettes/{recipe}/ingredients", {"food_id": egg, "portion_id": portion, "count": "2"})
    form = client.get(f"/nutrition/{DAY}/saisie?repas=lunch&aliment={recipe}", headers=HTMX).text
    assert 'name="servings"' in form and 'name="count"' not in form
    both = post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "lunch", "food_id": recipe, "servings": "1", "count": "2", "precision": "weighed"},
    )
    assert both.status_code == 200 and TEXT("catalog.error.quantity_both") in both.text
    assert entry_rows(migrated_engine) == []
    ok = post(client, f"/nutrition/{DAY}/entrees", {"meal": "lunch", "food_id": recipe, "servings": "1"})
    assert ok.status_code == 200
    (row,) = entry_rows(migrated_engine)
    assert (row.grams, row.servings, row.portion_id, row.portion_count) == (None, 100, None, None)


def test_both_modes_are_visible_in_the_add_and_edit_forms(
    client: TestClient, migrated_engine: Engine
) -> None:
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    add = client.get(f"/nutrition/{DAY}/saisie?repas=lunch&aliment={bread}", headers=HTMX).text
    for text in (TEXT("food_log.portion_legend"), TEXT("food_log.by_weight"), f"une tranche · 30{NBSP}g"):
        assert text in add
    post(client, f"/nutrition/{DAY}/entrees", {"meal": "lunch", "food_id": bread, "portion_id": str(slice_)})
    (row,) = entry_rows(migrated_engine)
    assert (row.grams, row.portion_id, row.portion_count) == (30, slice_, 100)  # the chip: count one
    edit = client.get(
        f"/nutrition/{DAY}/saisie?repas=lunch&entree={row.id}&aliment={bread}", headers=HTMX
    ).text
    for text in (TEXT("food_log.portion_legend"), TEXT("food_log.by_weight"), f"une tranche · 30{NBSP}g"):
        assert text in edit
    day = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    assert (
        f"une tranche · 30{NBSP}g" in day and "1 \u00d7 une tranche" not in day
    )  # count one reads as before
    weight = patch(client, f"/nutrition/entrees/{row.id}", {"meal": "lunch", "grams": "45"})
    assert weight.status_code == 200
    (row,) = entry_rows(migrated_engine)
    assert (row.grams, row.portion_id, row.portion_count) == (45, None, None)


def test_a_portion_weight_edit_does_not_move_past_grams(client: TestClient, migrated_engine: Engine) -> None:
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    egg, portion = make_food(migrated_engine, "Oeuf dur", EGG, ("un œuf", "50"))
    assert slice_ is not None and portion is not None
    post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "lunch", "food_id": bread, "portion_id": str(slice_), "count": "2"},
    )
    recipe = recipe_with_client(client)
    post(client, f"/recettes/{recipe}/ingredients", {"food_id": egg, "portion_id": portion, "count": "2"})
    foods.update_portion(migrated_engine, USER, bread, slice_, "une tranche", "40")
    foods.update_portion(migrated_engine, USER, egg, portion, "un œuf", "60")
    (row,) = entry_rows(migrated_engine)
    assert row.grams == 60
    assert recipes.get(migrated_engine, USER, recipe).total_grams == 100
    # saving the unchanged count keeps the stored grams (D-313); a new count uses the new weight
    same = patch(
        client,
        f"/nutrition/entrees/{row.id}",
        {"meal": "lunch", "portion_id": str(slice_), "count": "2", "precision": "weighed"},
    )
    assert same.status_code == 200 and entry_rows(migrated_engine)[0].grams == 60
    patch(
        client,
        f"/nutrition/entrees/{row.id}",
        {"meal": "lunch", "portion_id": str(slice_), "count": "3", "precision": "weighed"},
    )
    assert entry_rows(migrated_engine)[0].grams == 120


# --- a removed stored portion (D-313), review loop 1


def test_a_removed_stored_portion_keeps_an_unchanged_entry_but_refuses_a_new_count(
    client: TestClient, migrated_engine: Engine
) -> None:
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    assert slice_ is not None
    post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "lunch", "food_id": bread, "portion_id": str(slice_), "count": "2"},
    )
    (row,) = entry_rows(migrated_engine)
    foods.remove_portion(migrated_engine, USER, bread, slice_, NOW)
    form = client.get(
        f"/nutrition/{DAY}/saisie?repas=lunch&aliment={bread}&entree={row.id}", headers=HTMX
    ).text
    assert TEXT("food_log.portion_removed") in form and "une tranche" in form
    body = {"meal": "lunch", "portion_id": str(slice_), "precision": "weighed"}
    same = patch(client, f"/nutrition/entrees/{row.id}", {**body, "count": "2"})
    assert same.status_code == 200 and entry_rows(migrated_engine)[0].grams == 60
    changed = patch(client, f"/nutrition/entrees/{row.id}", {**body, "count": "3"})
    assert TEXT("catalog.error.portion_unavailable") in changed.text
    assert (entry_rows(migrated_engine)[0].grams, entry_rows(migrated_engine)[0].portion_count) == (60, 200)


def test_a_removed_stored_portion_keeps_an_unchanged_ingredient_but_refuses_a_new_count(
    client: TestClient, migrated_engine: Engine
) -> None:
    egg, portion = make_food(migrated_engine, "Oeuf dur", EGG, ("un œuf", "50"))
    recipe = recipe_with_client(client)
    post(client, f"/recettes/{recipe}/ingredients", {"food_id": egg, "portion_id": portion, "count": "2"})
    (row,) = item_rows(migrated_engine)
    assert portion is not None
    foods.remove_portion(migrated_engine, USER, egg, portion, NOW)
    page = client.get(f"/recettes/{recipe}", headers=PAGE).text
    assert TEXT("food_log.portion_removed") in page
    path = f"/recettes/{recipe}/ingredients/{row.id}"
    assert patch(client, path, {"portion_id": portion, "count": "2"}).status_code == 200
    assert item_rows(migrated_engine)[0].grams == 100
    changed = patch(client, path, {"portion_id": portion, "count": "3"})
    assert TEXT("catalog.error.portion_unavailable") in changed.text
    assert (item_rows(migrated_engine)[0].grams, item_rows(migrated_engine)[0].portion_count) == (100, 200)


def test_a_removed_stored_portion_without_a_count_keeps_the_stored_grams(
    client: TestClient, migrated_engine: Engine
) -> None:
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    assert slice_ is not None
    post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "lunch", "food_id": bread, "portion_id": str(slice_), "count": "2"},
    )
    (row,) = entry_rows(migrated_engine)
    foods.remove_portion(migrated_engine, USER, bread, slice_, NOW)
    done = patch(
        client,
        f"/nutrition/entrees/{row.id}",
        {"meal": "lunch", "portion_id": str(slice_), "precision": "weighed"},
    )
    assert done.status_code == 200
    assert (entry_rows(migrated_engine)[0].grams, entry_rows(migrated_engine)[0].portion_count) == (60, 200)


def test_a_removed_portion_refused_on_an_add_shows_the_error_by_the_chips(
    client: TestClient, migrated_engine: Engine
) -> None:
    egg, portion = make_food(migrated_engine, "Oeuf dur", EGG, ("un œuf", "50"))
    foods.add_portion(migrated_engine, USER, egg, "deux œufs", "100")
    assert portion is not None
    foods.remove_portion(migrated_engine, USER, egg, portion, NOW)
    recipe = recipe_with_client(client)
    refused = post(
        client, f"/recettes/{recipe}/ingredients", {"food_id": egg, "portion_id": portion, "count": "2"}
    )
    assert f'id="resultat-{egg}-portion-erreur"' in refused.text
    assert TEXT("catalog.error.portion_unavailable") in refused.text
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    assert slice_ is not None
    foods.remove_portion(migrated_engine, USER, bread, slice_, NOW)
    entry = post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "lunch", "food_id": bread, "portion_id": str(slice_), "count": "2", "precision": "weighed"},
    )
    assert 'saisie-lunch-portion-erreur"' in entry.text
    assert TEXT("catalog.error.portion_unavailable") in entry.text


def test_a_meal_text_commit_of_a_single_portion_stores_a_count_of_one(migrated_engine: Engine) -> None:
    from support.fake_llm import FakeLlm

    from upkeep.domain.meal_resolution import CommitBody, CommitItem
    from upkeep.services import meal_text
    from upkeep.services.meal_text import CaptureForm

    lentils, bowl = make_food(migrated_engine, "Lentilles", {"energy": "116"}, ("bol", "250"))
    answer = '{"items": [{"name": "lentilles", "quantity": 1, "unit": "bol"}]}'
    raw_id = meal_text.submit(
        migrated_engine,
        FakeLlm(answer),
        USER,
        CaptureForm("un bol de lentilles", DAY, "lunch"),
        NOW,
        TODAY,
    )
    body = CommitBody(DAY, "lunch", (CommitItem("0", lentils, "250", None, bowl),))
    meal_text.commit(migrated_engine, USER, raw_id, body, NOW, TODAY)
    (row,) = entry_rows(migrated_engine)
    assert (row.grams, row.portion_id, row.portion_count) == (250, bowl, 100)


def test_leaving_a_portion_for_the_weight_prefills_the_grams_just_computed(
    client: TestClient, migrated_engine: Engine
) -> None:
    bread, slice_ = make_food(migrated_engine, "Pain", BREAD, ("une tranche", "30"))
    url = f"/nutrition/{DAY}/saisie?repas=lunch&aliment={bread}&portion_id=&count=1,5&depuis={slice_}"
    form = client.get(url, headers=HTMX).text
    assert 'name="grams"' in form and 'value="45"' in form
