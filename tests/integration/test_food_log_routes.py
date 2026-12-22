"""The food log pages through the TestClient (docs/ui-spec.md "N3 — "; D-050, D-142 to D-146):
every route's success and refusal fragments, out-of-band totals, forged ids, invalid dates."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from request_status import triggers_without_slot
from sqlalchemy.engine import Engine
from test_web_pages import assert_secure_page

from upkeep.config import Settings
from upkeep.services import devices, food_log, foods, recipes
from upkeep.services.food_log import EntryInput
from upkeep.services.foods import FoodForm
from upkeep.services.recipes import RecipeForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
DAY = TODAY.isoformat()
KCAL = "\N{NO-BREAK SPACE}kcal"


def lentils(engine: Engine) -> tuple[int, int]:
    item = foods.create(
        engine, USER, FoodForm("Lentilles vertes, cuites", "cooked", None, {"energy": "116"}), NOW
    )
    return item, foods.add_portion(engine, USER, item, "un bol", "200")


def bolo(engine: Engine, food_id: int) -> int:
    recipe = recipes.create(engine, USER, RecipeForm("Bolognaise maison", "4", None), NOW)
    recipes.add_item(engine, USER, recipe, food_id, "400")
    return recipe  # 464 kcal, 116 per serving


def post(client: TestClient, path: str, body: dict[str, object]) -> object:
    return client.post(path, json=body, headers=HTMX)


def entry_ids(engine: Engine) -> list[int]:
    with engine.connect() as connection:
        query = sa.select(schema.food_entry.c.id).where(schema.food_entry.c.deleted_at.is_(None))
        return list(connection.execute(query.order_by(schema.food_entry.c.id)).scalars())


# --- pages


def test_the_day_page_is_secure_has_four_meals_and_is_french(client: TestClient) -> None:
    page = client.get("/nutrition", headers=PAGE)
    assert_secure_page(page, 200)
    for key in ("meal.breakfast", "meal.lunch", "meal.snack", "meal.dinner", "food_log.totals_heading"):
        assert TEXT(key) in page.text
    assert "Mardi 3 novembre 2026" in page.text
    assert page.text.count(TEXT("food_log.empty_meal")) == 4
    assert triggers_without_slot(page.text) == []
    assert 'aria-current="page"' in page.text


def test_a_past_day_and_a_future_day(client: TestClient) -> None:
    past = client.get("/nutrition/2026-10-01", headers=PAGE)
    assert_secure_page(past, 200)
    assert TEXT("food_log.future_notice") not in past.text
    future = client.get("/nutrition/2027-01-01", headers=PAGE)
    assert_secure_page(future, 200)
    assert TEXT("food_log.future_notice") in future.text
    assert 'hx-get="/nutrition/2027-01-01/ajout' not in future.text  # no « Ajouter » on a future day
    assert 'id="saisie-lunch' not in client.get("/nutrition/2027-01-01?repas=lunch", headers=PAGE).text


@pytest.mark.parametrize(
    "path",
    [
        "/nutrition/not-a-date",
        "/nutrition/2026-13-01",
        "/nutrition/2026-02-30",
        "/nutrition/20261103",
        "/nutrition/zzz/ajout?repas=lunch",
        "/nutrition/2026-11-03/ajout?repas=brunch",
        "/nutrition/2026-11-03/ajout",
        "/nutrition/2026-11-03/recherche?repas=brunch",
        "/nutrition/2026-11-03/saisie?repas=lunch",
        "/nutrition/2026-11-03/saisie?repas=lunch&aliment=999",
        "/nutrition/2026-11-03/saisie?repas=lunch&aliment=0",
        "/nutrition?date=garbage",
    ],
)
def test_bad_dates_meals_and_ids_are_404(client: TestClient, path: str) -> None:
    headers = HTMX if "/ajout" in path else PAGE
    assert client.get(path, headers=headers).status_code == 404


def test_the_date_picker_redirects(client: TestClient) -> None:
    redirect = client.get("/nutrition?date=2026-10-31", headers=PAGE, follow_redirects=False)
    assert (redirect.status_code, redirect.headers["location"]) == (303, "/nutrition/2026-10-31")


def test_the_add_panel_is_a_fragment_for_htmx_and_a_redirect_for_a_navigation(
    client: TestClient, migrated_engine: Engine
) -> None:
    lentils(migrated_engine)
    redirect = client.get(f"/nutrition/{DAY}/ajout?repas=lunch", headers=PAGE, follow_redirects=False)
    assert (redirect.status_code, redirect.headers["location"]) == (
        303,
        f"/nutrition/{DAY}?repas=lunch#repas-lunch",
    )
    panel = client.get(f"/nutrition/{DAY}/ajout?repas=lunch", headers=HTMX)
    assert panel.status_code == 200 and "<html" not in panel.text
    assert TEXT("food_log.recent_empty") in panel.text
    closed = client.get(f"/nutrition/{DAY}/ajout?repas=lunch&ferme=1", headers=HTMX)
    assert closed.status_code == 200 and TEXT("food_log.recent_empty") not in closed.text
    opened = client.get(f"/nutrition/{DAY}?repas=lunch", headers=PAGE)
    assert_secure_page(opened, 200)
    assert TEXT("food_log.add_heading.lunch") in opened.text


def test_search_results_and_the_recent_list(client: TestClient, migrated_engine: Engine) -> None:
    food_id, _ = lentils(migrated_engine)
    recipe = bolo(migrated_engine, food_id)
    hits = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q=lent", headers=HTMX)
    assert "un bol" in hits.text and "Lentilles vertes, cuites" in hits.text
    assert "Bolognaise" not in hits.text
    recipe_hit = client.get(f"/nutrition/{DAY}/recherche?repas=dinner&q=bolo", headers=HTMX)
    assert "Bolognaise maison" in recipe_hit.text and TEXT("food_log.tag_recipe") in recipe_hit.text
    assert TEXT("food_log.recipe_chip") in recipe_hit.text
    nothing = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q=zzzz", headers=HTMX)
    assert "zzzz" in nothing.text
    assert (
        TEXT("food_log.recent_empty")
        in client.get(f"/nutrition/{DAY}/recherche?repas=lunch", headers=HTMX).text
    )
    post(client, f"/nutrition/{DAY}/entrees", {"meal": "lunch", "food_id": recipe, "servings": "1"})
    recent = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q=", headers=HTMX)
    assert "Bolognaise maison" in recent.text and TEXT("food_log.recent_empty") not in recent.text
    long_query = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q={'a' * 5000}", headers=HTMX)
    assert long_query.status_code == 200


# --- the quantity form


def test_the_stepper_writes_nothing(client: TestClient, migrated_engine: Engine) -> None:
    food_id, portion = lentils(migrated_engine)
    base = f"/nutrition/{DAY}/saisie?repas=lunch&aliment={food_id}"
    assert 'value="100"' in client.get(base, headers=HTMX).text
    assert 'value="110"' in client.get(base + "&grammes=100&pas=grams:up", headers=HTMX).text
    assert 'value="90"' in client.get(base + "&grammes=100&pas=grams:down", headers=HTMX).text
    counted = client.get(base + f"&portion_id={portion}", headers=HTMX).text
    assert 'name="count"' in counted and 'value="1"' in counted and "Soit 200" in counted
    assert entry_ids(migrated_engine) == []


def test_the_recipe_form_steps_servings(client: TestClient, migrated_engine: Engine) -> None:
    recipe = bolo(migrated_engine, lentils(migrated_engine)[0])
    form = client.get(
        f"/nutrition/{DAY}/saisie?repas=dinner&aliment={recipe}&portions=1&pas=servings:up", headers=HTMX
    )
    assert 'value="1,50"' in form.text


# --- writes


def test_a_chip_logs_one_entry_and_returns_the_section_the_totals_and_the_announcement(
    client: TestClient, migrated_engine: Engine
) -> None:
    food_id, portion = lentils(migrated_engine)
    response = post(
        client, f"/nutrition/{DAY}/entrees", {"meal": "lunch", "food_id": food_id, "portion_id": str(portion)}
    )
    assert response.status_code == 200 and "<html" not in response.text
    assert 'id="repas-lunch"' in response.text and "un bol" in response.text
    assert f"232{KCAL}" in response.text
    assert 'id="jour-panneaux"' in response.text and 'hx-swap-oob="true"' in response.text
    assert 'id="annonce"' in response.text and "Lentilles vertes, cuites" in response.text
    assert triggers_without_slot(response.text) == []
    (entry,) = entry_ids(migrated_engine)
    with migrated_engine.connect() as connection:
        row = connection.execute(sa.select(schema.food_entry)).one()
    assert (row.id, row.grams, row.servings, row.portion_id, row.precision, row.local_date) == (
        entry, 200, None, portion, "estimated", DAY,
    )  # fmt: skip


def test_a_recipe_chip_logs_a_serving_and_the_quantity_form_logs_grams(
    client: TestClient, migrated_engine: Engine
) -> None:
    food_id, _ = lentils(migrated_engine)
    recipe = bolo(migrated_engine, food_id)
    one = post(client, f"/nutrition/{DAY}/entrees", {"meal": "dinner", "food_id": recipe, "servings": "1"})
    assert f"116{KCAL}" in one.text and "1 portion" in one.text
    typed = post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "snack", "food_id": food_id, "grams": "50", "precision": "weighed"},
    )
    assert f"58{KCAL}" in typed.text and f"174{KCAL}" in typed.text  # the day total, out of band
    assert TEXT("precision.weighed") in typed.text


def test_a_refused_chip_shows_the_message_in_the_panel_and_writes_nothing(
    client: TestClient, migrated_engine: Engine
) -> None:
    food_id, _ = lentils(migrated_engine)
    refused = post(
        client, f"/nutrition/{DAY}/entrees", {"meal": "lunch", "food_id": food_id, "servings": "1"}
    )
    assert refused.status_code == 200 and TEXT("catalog.error.servings_not_recipe") in refused.text
    future = post(
        client,
        "/nutrition/2027-01-01/entrees",
        {"meal": "lunch", "food_id": food_id, "grams": "10", "precision": "weighed"},
    )
    assert future.status_code == 200 and TEXT("catalog.error.date_in_future") in future.text
    assert entry_ids(migrated_engine) == []


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"grams": ""}, "catalog.error.quantity_required"),
        ({"grams": "0"}, "catalog.error.must_be_positive"),
        ({"grams": "9999"}, "catalog.error.entry_too_large"),
        ({"grams": "abc"}, "catalog.error.not_a_number.grams"),
        ({"grams": "10", "servings": "1"}, "catalog.error.servings_not_recipe"),
        ({"grams": "10", "precision": "guess"}, "catalog.error.invalid_choice"),
    ],
)
def test_a_refused_quantity_form_keeps_the_typed_text_and_marks_the_field(
    client: TestClient, migrated_engine: Engine, body: dict[str, str], message: str
) -> None:
    food_id, _ = lentils(migrated_engine)
    response = post(
        client,
        f"/nutrition/{DAY}/entrees",
        {"meal": "lunch", "food_id": food_id, "precision": "weighed", **body},
    )
    assert response.status_code == 200 and TEXT(message) in response.text
    assert 'id="annonce"' in response.text and 'name="grams"' in response.text
    if body["grams"] != "" and "precision" not in body and "servings" not in body:
        assert 'aria-invalid="true"' in response.text
    assert entry_ids(migrated_engine) == []


def test_a_recipe_refuses_both_quantities(client: TestClient, migrated_engine: Engine) -> None:
    food_id, _ = lentils(migrated_engine)
    recipe = bolo(migrated_engine, food_id)
    body = {"meal": "dinner", "food_id": recipe, "grams": "10", "servings": "1", "precision": "weighed"}
    assert TEXT("catalog.error.quantity_both") in post(client, f"/nutrition/{DAY}/entrees", body).text
    assert entry_ids(migrated_engine) == []


def test_forged_ids_and_bodies(client: TestClient, migrated_engine: Engine) -> None:
    food_id, portion = lentils(migrated_engine)
    other = foods.create(migrated_engine, USER, FoodForm("Riz", "raw", None, {"energy": "1"}), NOW)
    path = f"/nutrition/{DAY}/entrees"
    for body in (
        {"meal": "lunch", "food_id": 9999, "grams": "5"},
        {"meal": "lunch", "food_id": 0, "grams": "5"},
        {"meal": "lunch", "food_id": -3, "grams": "5"},
        {"meal": "lunch", "food_id": other, "portion_id": str(portion)},
        {"meal": "lunch", "food_id": food_id, "portion_id": "9999"},
        {"meal": "brunch", "food_id": food_id, "grams": "5"},
        {"food_id": food_id, "grams": "5"},
        {"meal": "lunch", "grams": "5"},
    ):
        assert post(client, path, body).status_code == 404, body
    assert client.post(path, json={"meal": "lunch", "food_id": "abc"}, headers=HTMX).status_code in (404, 422)
    assert client.post(path, json=[1, 2], headers=HTMX).status_code in (404, 422)
    assert entry_ids(migrated_engine) == []


def test_an_archived_food_is_refused_with_its_message(client: TestClient, migrated_engine: Engine) -> None:
    food_id, portion = lentils(migrated_engine)
    foods.set_archived(migrated_engine, USER, food_id, NOW)
    response = post(
        client, f"/nutrition/{DAY}/entrees", {"meal": "lunch", "food_id": food_id, "portion_id": str(portion)}
    )
    assert response.status_code == 200 and TEXT("catalog.error.food_unavailable") in response.text
    assert entry_ids(migrated_engine) == []


def test_non_get_requests_are_json_only(client: TestClient, migrated_engine: Engine) -> None:
    food_id, _ = lentils(migrated_engine)
    (entry,) = food_log.add_entries(
        migrated_engine, USER, TODAY, [EntryInput("lunch", food_id, grams="100")], NOW, TODAY
    )
    calls = [
        ("POST", f"/nutrition/{DAY}/entrees"),
        ("PATCH", f"/nutrition/entrees/{entry}"),
        ("DELETE", f"/nutrition/entrees/{entry}"),
        ("POST", f"/nutrition/{DAY}/complet"),
        ("DELETE", f"/nutrition/{DAY}/complet"),
        ("POST", "/recettes"),
    ]
    for method, path in calls:
        form = client.request(
            method, path, data={"meal": "lunch", "food_id": str(food_id), "grams": "5"}, headers=HTMX
        )
        assert form.status_code == 415, (method, path)
    assert entry_ids(migrated_engine) == [entry]


def test_unpaired_requests_cannot_read_or_write(unpaired_client: TestClient) -> None:
    assert unpaired_client.get("/nutrition", headers=PAGE, follow_redirects=False).status_code in (
        303,
        401,
        403,
    )
    assert unpaired_client.post(f"/nutrition/{DAY}/entrees", json={}, headers=HTMX).status_code in (401, 403)


def test_edit_changes_quantity_and_meal_and_refreshes_both_sections(
    client: TestClient, migrated_engine: Engine
) -> None:
    food_id, _ = lentils(migrated_engine)
    (entry,) = food_log.add_entries(
        migrated_engine, USER, TODAY, [EntryInput("lunch", food_id, grams="100")], NOW, TODAY
    )
    moved = client.patch(
        f"/nutrition/entrees/{entry}",
        json={"meal": "dinner", "grams": "200", "precision": "weighed"},
        headers=HTMX,
    )
    assert moved.status_code == 200
    assert 'id="repas-dinner"' in moved.text and 'id="repas-lunch"' in moved.text  # old meal refreshed too
    assert f"232{KCAL}" in moved.text and TEXT("food_log.empty_meal") in moved.text
    refused = client.patch(
        f"/nutrition/entrees/{entry}",
        json={"meal": "dinner", "grams": "", "precision": "weighed"},
        headers=HTMX,
    )
    assert refused.status_code == 200 and TEXT("catalog.error.quantity_required") in refused.text
    assert food_log.day(migrated_engine, USER, TODAY, TODAY).totals.values["energy"] == 232
    for bad in (9999, 0, -1):
        assert (
            client.patch(
                f"/nutrition/entrees/{bad}", json={"meal": "lunch", "grams": "1"}, headers=HTMX
            ).status_code
            == 404
        )


def _sections(html: str) -> list[tuple[str, bool]]:
    """The meal sections of a write answer, in order: (meal key, swapped out of band)."""
    found = re.findall(r'<section class="meal" id="repas-(\w+)"[^>]*?(hx-swap-oob="true")?>', html)
    return [(key, bool(oob)) for key, oob in found]


@pytest.mark.parametrize(("source", "target"), [("lunch", "breakfast"), ("lunch", "dinner")])
def test_a_meal_move_answers_the_old_meal_first_as_the_target(
    client: TestClient, migrated_engine: Engine, source: str, target: str
) -> None:
    """The edit form targets the old meal's section: the answer's first section (the main swap)
    is the old meal, the new one comes out of band, whatever their order in the day (fix R6)."""
    food_id, _ = lentils(migrated_engine)
    (entry,) = food_log.add_entries(
        migrated_engine, USER, TODAY, [EntryInput(source, food_id, grams="100")], NOW, TODAY
    )
    body = {"meal": target, "grams": "100", "precision": "weighed"}
    moved = client.patch(f"/nutrition/entrees/{entry}", json=body, headers=HTMX)
    assert moved.status_code == 200
    assert _sections(moved.text) == [(source, False), (target, True)]
    quick = food_log.add_quick(
        migrated_engine, USER, TODAY, food_log.QuickInput(source, "Resto", {"energy": "500"}), NOW, TODAY
    )
    moved = client.patch(f"/nutrition/rapides/{quick}", json={"meal": target, "energy": "500"}, headers=HTMX)
    assert moved.status_code == 200
    assert _sections(moved.text) == [(source, False), (target, True)]


def test_delete_soft_deletes_and_the_totals_drop(client: TestClient, migrated_engine: Engine) -> None:
    food_id, _ = lentils(migrated_engine)
    first, _second = food_log.add_entries(
        migrated_engine, USER, TODAY,
        [EntryInput("lunch", food_id, grams="100"), EntryInput("lunch", food_id, grams="100")], NOW, TODAY,
    )  # fmt: skip
    response = client.request("DELETE", f"/nutrition/entrees/{first}", json={}, headers=HTMX)
    assert response.status_code == 200 and f"116{KCAL}" in response.text and f"232{KCAL}" not in response.text
    with migrated_engine.connect() as connection:
        rows = connection.execute(sa.select(schema.food_entry.c.id, schema.food_entry.c.deleted_at)).all()
    assert len(rows) == 2 and {r.id: r.deleted_at is not None for r in rows}[first]
    assert client.request("DELETE", f"/nutrition/entrees/{first}", json={}, headers=HTMX).status_code == 404


def test_complete_and_reopen_and_the_future_refusal(client: TestClient) -> None:
    done = client.post(f"/nutrition/{DAY}/complet", json={}, headers=HTMX)
    assert done.status_code == 200 and TEXT("food_log.complete_announce") in done.text
    assert TEXT("food_log.reopen_announce") not in done.text
    assert "Rouvrir" in client.get(f"/nutrition/{DAY}", headers=PAGE).text
    reopened = client.request("DELETE", f"/nutrition/{DAY}/complet", json={}, headers=HTMX)
    assert reopened.status_code == 200 and TEXT("food_log.reopen_announce") in reopened.text
    assert "Rouvrir" not in client.get(f"/nutrition/{DAY}", headers=PAGE).text
    future = client.post("/nutrition/2027-01-01/complet", json={}, headers=HTMX)
    assert future.status_code == 200 and TEXT("catalog.error.date_in_future") in future.text
    assert client.post("/nutrition/nope/complet", json={}, headers=HTMX).status_code == 404


def test_an_archived_food_still_shows_in_past_days_with_its_tag(
    client: TestClient, migrated_engine: Engine
) -> None:
    food_id, _ = lentils(migrated_engine)
    food_log.add_entries(
        migrated_engine, USER, date(2026, 11, 2), [EntryInput("lunch", food_id, grams="100")], NOW, TODAY
    )
    foods.set_archived(migrated_engine, USER, food_id, NOW)
    page = client.get("/nutrition/2026-11-02", headers=PAGE)
    assert (
        "Lentilles vertes, cuites" in page.text
        and TEXT("tag.archived_m") in page.text
        and f"116{KCAL}" in page.text
    )
    assert "Lentilles" not in client.get(
        f"/nutrition/{DAY}/recherche?repas=lunch&q=lent", headers=HTMX
    ).text.replace("Aucun aliment ne correspond", "").replace(TEXT("food_log.no_match", query="lent"), "")


def test_partial_totals_are_marked(client: TestClient, migrated_engine: Engine) -> None:
    food_id, _ = lentils(migrated_engine)
    food_log.add_entries(
        migrated_engine, USER, TODAY, [EntryInput("lunch", food_id, grams="100")], NOW, TODAY
    )
    page = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    assert TEXT("food_log.partial") in page


def test_the_day_page_after_midnight_in_brussels_is_the_next_day(
    settings: Settings, migrated_engine: Engine
) -> None:
    """23:30 UTC on 3 November is 00:30 on 4 November in Brussels (D-065)."""
    late = datetime(2026, 11, 3, 23, 30, tzinfo=UTC)
    app = create_app(settings, migrated_engine, clock=lambda: late, run_scheduler=False)
    with TestClient(app) as client:
        token = devices.pair(
            migrated_engine, devices.add_device(migrated_engine, "late", late).code, late
        ).token
        assert token is not None
        client.cookies.set(COOKIE_NAME, token)
        page = client.get("/nutrition", headers=PAGE)
        assert "Mercredi 4 novembre 2026" in page.text
        food_id, _ = lentils(migrated_engine)
        post(
            client,
            "/nutrition/2026-11-04/entrees",
            {"meal": "lunch", "food_id": food_id, "grams": "10", "precision": "weighed"},
        )
        assert (
            entry_ids(migrated_engine)
            and food_log.day(migrated_engine, USER, date(2026, 11, 4), date(2026, 11, 4)).totals.values[
                "energy"
            ]
            == 12
        )


def test_the_day_panel_list_is_the_extension_point(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from upkeep.web.routes import food_log as routes

    seen: list[str] = []
    real = routes.day_panels

    def spy(request: object, view: object) -> list[routes.DayPanel]:
        seen.append(type(view).__name__)
        return real(request, view)  # type: ignore[arg-type]

    monkeypatch.setattr(routes, "day_panels", spy)
    client.get("/nutrition", headers=PAGE)
    assert seen == ["DayView"]


def test_no_inline_script_style_or_external_resource_on_the_day_fragments(
    client: TestClient, migrated_engine: Engine
) -> None:
    food_id, portion = lentils(migrated_engine)
    texts = [
        client.get("/nutrition", headers=PAGE).text,
        client.get(f"/nutrition/{DAY}/ajout?repas=lunch", headers=HTMX).text,
        client.get(f"/nutrition/{DAY}/saisie?repas=lunch&aliment={food_id}", headers=HTMX).text,
        post(
            client,
            f"/nutrition/{DAY}/entrees",
            {"meal": "lunch", "food_id": food_id, "portion_id": str(portion)},
        ).text,
    ]
    for text in texts:
        assert not re.search(
            r"<style|style=|<script(?![^>]*src=)|\son[a-z]+=|https?://(?!testserver)", text
        ), text[:200]


@pytest.mark.parametrize(
    ("path", "neighbour", "missing"),
    [
        ("/nutrition/9999-12-31", "/nutrition/9999-12-30", "food_log.next"),
        ("/nutrition/0001-01-01", "/nutrition/0001-01-02", "food_log.prev"),
    ],
)
def test_the_first_and_last_days_have_no_link_past_the_calendar(
    client: TestClient, path: str, neighbour: str, missing: str
) -> None:
    page = client.get(path, headers=PAGE)
    assert_secure_page(page, 200)
    assert f'href="{neighbour}"' in page.text and TEXT(missing) not in page.text
