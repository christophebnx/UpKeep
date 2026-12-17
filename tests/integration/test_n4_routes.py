"""The plan and exclusion pages through the TestClient (docs/ui-spec.md "N4 — "; D-050, D-153,
D-154): JSON-only writes, origin and pairing checks, validation messages, 404s, forged ids."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_web_pages import assert_secure_page

from upkeep.services import foods
from upkeep.services.foods import FoodForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
DAY = date(2026, 11, 3).isoformat()


def count(engine: Engine, table: sa.Table) -> int:
    with engine.connect() as connection:
        return connection.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()


def make_plan(client: TestClient, **body: str) -> int:
    response = client.post("/plans", json={"start": DAY, "energy": "2200", **body}, headers=HTMX)
    assert response.status_code == 204
    return int(response.headers["hx-redirect"].rsplit("/", 1)[1])


def lentils(engine: Engine) -> int:
    return foods.create(engine, USER, FoodForm("Lentilles", "cooked", None, {"energy": "116"}), NOW)


# --- plans: pages and success


def test_plan_pages_are_secure_html(client: TestClient) -> None:
    assert_secure_page(client.get("/plans", headers=PAGE), 200)
    assert_secure_page(client.get("/plans/nouveau", headers=PAGE), 200)
    plan_id = make_plan(client, name="Maintien", sugars="50", fibre="30")
    assert_secure_page(client.get(f"/plans/{plan_id}", headers=PAGE), 200)
    listing = client.get("/plans", headers=PAGE)
    assert "Maintien" in listing.text
    edit = client.get(f"/plans/{plan_id}", headers=PAGE).text
    assert 'value="50"' in edit and 'value="30"' in edit and 'value="2200"' in edit
    assert_secure_page(client.get("/exclusions", headers=PAGE), 200)


def test_create_redirects_to_the_plan_and_the_new_form_offers_the_closing(client: TestClient) -> None:
    first = make_plan(client, start="2026-10-01", name="Alpha")
    second = make_plan(client, start="2026-10-20", name="Beta")
    assert first != second
    form = client.get("/plans/nouveau?debut=2026-11-01", headers=PAGE).text
    assert TEXT("plan.close_previous", title="Alpha", end="31/10/2026") in form  # the default judges
    assert 'name="close_previous"' in form and "checked" in form.split('name="close_previous"')[1][:80]
    assert 'name="make_default"' in form and TEXT("plan.make_default_first") not in form


def test_new_form_with_a_bad_start_falls_back_to_today(client: TestClient) -> None:
    assert client.get("/plans/nouveau?debut=pas-une-date", headers=PAGE).status_code == 200


# --- plans: refusals (200 with messages, nothing written)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"energy": ""}, "catalog.error.required"),
        ({"start": ""}, "catalog.error.required"),
        ({"start": "31/12/2026"}, "catalog.error.bad_date"),
        ({"end": "2026-10-01"}, "catalog.error.end_before_start"),
        ({"end": "demain"}, "catalog.error.bad_date"),
        ({"energy": "20000"}, None),
        ({"energy": "100"}, None),
        ({"protein": "5000"}, None),
        ({"sugars": "0,01"}, None),
        ({"energy": "22,5"}, None),
        ({"energy": "abc"}, None),
        ({"name": "x" * 61}, "catalog.error.too_long"),
    ],
)
def test_invalid_plans_are_refused_with_a_message_and_nothing_written(
    client: TestClient, migrated_engine: Engine, body: dict[str, str], message: str | None
) -> None:
    response = client.post("/plans", json={"start": DAY, "energy": "2200", **body}, headers=HTMX)
    assert response.status_code == 200 and "hx-redirect" not in response.headers
    assert 'aria-invalid="true"' in response.text or "field__error" in response.text
    if message is not None:
        assert TEXT(message, max=60) in response.text
    assert count(migrated_engine, schema.nutrition_plan) == 0


def test_out_of_range_messages_name_the_bounds(client: TestClient) -> None:
    low = client.post("/plans", json={"start": DAY, "energy": "100"}, headers=HTMX).text
    assert "500" in low and "10" in low and "kcal" in low
    high = client.post("/plans", json={"start": DAY, "energy": "2200", "protein": "5000"}, headers=HTMX).text
    assert "g." in high and "1" in high


def test_overlap_is_accepted_on_create_and_update(client: TestClient, migrated_engine: Engine) -> None:
    make_plan(client, start="2026-10-01", end="2026-10-31", name="A")
    b = make_plan(client, start="2026-11-01", name="B")
    created = client.post("/plans", json={"start": "2026-10-15", "energy": "1900", "name": "C"}, headers=HTMX)
    assert created.status_code == 204
    patched = client.patch(f"/plans/{b}", json={"start": "2026-10-20", "energy": "2200"}, headers=HTMX)
    assert patched.status_code == 200 and TEXT("status.saved") in patched.text
    assert count(migrated_engine, schema.nutrition_plan) == 3
    assert "plan_overlap" not in client.get("/plans", headers=PAGE).text


def test_create_with_the_two_checkboxes(client: TestClient, migrated_engine: Engine) -> None:
    first = make_plan(client, start="2026-10-01", name="A")
    body = {
        "start": "2026-11-01",
        "energy": "1900",
        "name": "B",
        "close_previous": "on",
        "make_default": "on",
    }
    second = int(client.post("/plans", json=body, headers=HTMX).headers["hx-redirect"].rsplit("/", 1)[1])
    with migrated_engine.connect() as connection:
        stored = {r.id: r for r in connection.execute(sa.select(schema.nutrition_plan))}
    assert stored[first].end_date == "2026-10-31" and not stored[first].is_default
    assert stored[second].is_default and stored[second].end_date is None
    third = make_plan(client, start="2026-12-01", name="C")  # no checkbox: nothing closed, not default
    with migrated_engine.connect() as connection:
        stored = {r.id: r for r in connection.execute(sa.select(schema.nutrition_plan))}
    assert stored[second].end_date is None and not stored[third].is_default


def test_set_default_route(client: TestClient, migrated_engine: Engine) -> None:
    first = make_plan(client, name="A")
    second = make_plan(client, name="B")
    page = client.get(f"/plans/{second}", headers=PAGE).text
    assert f'hx-post="/plans/{second}/defaut"' in page and TEXT("plan.set_default") in page
    saved = client.post(f"/plans/{second}/defaut", json={}, headers=HTMX)
    assert saved.status_code == 200 and TEXT("plan.is_default") in saved.text
    assert 'id="annonce"' in saved.text and TEXT("plan.default_saved", title="").strip(" .") in saved.text
    listing = client.get("/plans", headers=PAGE).text
    assert listing.count(TEXT("plan.default_tag")) == 1
    assert TEXT("plan.is_default") in client.get(f"/plans/{second}", headers=PAGE).text
    assert TEXT("plan.is_default") not in client.get(f"/plans/{first}", headers=PAGE).text
    assert client.post("/plans/999/defaut", json={}, headers=HTMX).status_code == 404
    assert client.post("/plans/0/defaut", json={}, headers=HTMX).status_code == 404
    assert client.post(f"/plans/{second}/defaut", data="x=1", headers=HTMX).status_code in (400, 415, 422)


def test_plans_list_and_page_show_the_overlaps_and_the_judging_plan(client: TestClient) -> None:
    a = make_plan(client, start="2026-10-01", name="Alpha")
    b = make_plan(client, start="2026-10-15", end="2026-12-31", name="Beta")
    listing = client.get("/plans", headers=PAGE).text
    assert TEXT("plan.default_tag") in listing and TEXT("plan.used_today_tag") in listing
    assert TEXT("plan.overlaps_label") in listing
    page = client.get(f"/plans/{b}", headers=PAGE).text
    assert TEXT("plan.overlaps_label") in page and f'href="/plans/{a}"' in page


def test_the_delete_confirmation_names_the_next_default(client: TestClient) -> None:
    default = make_plan(client, start="2026-10-01", name="Alpha")
    other = make_plan(client, start="2026-10-15", name="Beta")
    confirm = client.get(f"/plans/{default}/suppression", headers=HTMX).text
    assert TEXT("plan.delete_next_default", title="Beta") in confirm
    not_default = client.get(f"/plans/{other}/suppression", headers=HTMX).text
    assert "Le plan par défaut sera" not in not_default
    alone = client.get(f"/plans/{default}/suppression?annuler=1", headers=HTMX)
    assert alone.status_code == 200


def test_patch_saves_and_refuses_in_the_form(client: TestClient) -> None:
    plan_id = make_plan(client)
    saved = client.patch(f"/plans/{plan_id}", json={"start": DAY, "energy": "2400"}, headers=HTMX)
    assert saved.status_code == 200 and TEXT("status.saved") in saved.text and 'value="2400"' in saved.text
    refused = client.patch(f"/plans/{plan_id}", json={"start": DAY, "energy": ""}, headers=HTMX)
    assert refused.status_code == 200 and TEXT("catalog.error.required") in refused.text
    assert 'value=""' in refused.text  # the typed (empty) energy is shown again
    assert 'value="2400"' in client.get(f"/plans/{plan_id}", headers=PAGE).text


def test_delete_is_soft_and_redirects_to_the_list(client: TestClient, migrated_engine: Engine) -> None:
    plan_id = make_plan(client)
    assert client.get(f"/plans/{plan_id}/suppression", headers=HTMX).status_code == 200
    gone = client.request("DELETE", f"/plans/{plan_id}", json={}, headers=HTMX)
    assert gone.status_code == 204 and gone.headers["hx-redirect"] == "/plans?supprime=1"
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(schema.nutrition_plan.c.deleted_at)).scalar_one() is not None
    assert client.get(f"/plans/{plan_id}", headers=PAGE).status_code == 404
    assert client.get("/plans?supprime=1", headers=PAGE).status_code == 200


# --- plans: ids, media type, origin, pairing


@pytest.mark.parametrize(
    "call",
    [
        ("GET", "/plans/999"),
        ("GET", "/plans/999/suppression"),
        ("PATCH", "/plans/999"),
        ("DELETE", "/plans/999"),
        ("GET", "/plans/99999999999999999999"),
        ("PATCH", "/exclusions/999"),
        ("DELETE", "/exclusions/999"),
        ("DELETE", "/exclusions/99999999999999999999"),
    ],
)
def test_unknown_ids_are_404(client: TestClient, call: tuple[str, str]) -> None:
    method, path = call
    body = {"start": DAY, "energy": "2200", "kind": "limited"} if method == "PATCH" else {}
    kwargs = {"json": body} if method != "GET" else {}
    assert client.request(method, path, headers={**HTMX, **PAGE}, **kwargs).status_code == 404


def test_a_non_numeric_plan_id_is_422(client: TestClient) -> None:
    assert client.get("/plans/abc", headers=PAGE).status_code in (404, 422)


def test_non_get_requests_are_json_only(client: TestClient, migrated_engine: Engine) -> None:
    plan_id = make_plan(client)
    food = lentils(migrated_engine)
    calls = [
        ("POST", "/plans", {"start": DAY, "energy": "2200"}),
        ("PATCH", f"/plans/{plan_id}", {"start": DAY, "energy": "2200"}),
        ("DELETE", f"/plans/{plan_id}", {}),
        ("POST", "/exclusions", {"food_id": str(food), "kind": "refused"}),
    ]
    for method, path, data in calls:
        assert client.request(method, path, data=data, headers=HTMX).status_code == 415, (method, path)
    assert count(migrated_engine, schema.nutrition_plan) == 1
    assert count(migrated_engine, schema.food_exclusion) == 0


def test_a_foreign_origin_cannot_write(client: TestClient, migrated_engine: Engine) -> None:
    foreign = {**HTMX, "origin": "http://evil.example"}
    assert client.post("/plans", json={"start": DAY, "energy": "2200"}, headers=foreign).status_code == 403
    assert (
        client.post("/exclusions", json={"term": "porc", "kind": "refused"}, headers=foreign).status_code
        == 403
    )
    assert count(migrated_engine, schema.nutrition_plan) == 0
    assert count(migrated_engine, schema.food_exclusion) == 0


def test_unpaired_requests_cannot_read_or_write(unpaired_client: TestClient) -> None:
    for path in ("/plans", "/plans/nouveau", "/exclusions", "/exclusions/recherche?q=a"):
        assert unpaired_client.get(path, headers=PAGE, follow_redirects=False).status_code in (303, 401, 403)
    for path in ("/plans", "/exclusions"):
        assert unpaired_client.post(path, json={}, headers=HTMX).status_code in (401, 403)


def test_oversize_text_fields_are_422(client: TestClient) -> None:
    assert (
        client.post(
            "/plans", json={"start": DAY, "energy": "2200", "name": "x" * 201}, headers=HTMX
        ).status_code
        == 422
    )
    assert (
        client.post("/exclusions", json={"term": "x" * 201, "kind": "refused"}, headers=HTMX).status_code
        == 422
    )


# --- goals: nutrition metrics are plans (D-151)


def test_a_goal_on_a_nutrition_metric_is_422_and_the_chooser_links_to_the_plans(
    client: TestClient, migrated_engine: Engine
) -> None:
    response = client.post(
        "/objectifs",
        json={"metric_key": "nutrition.energy", "comparator": "at_most", "target": "2000"},
        headers=HTMX,
    )
    assert response.status_code == 422
    assert count(migrated_engine, schema.goal) == 0
    chooser = client.get("/objectifs/nouveau?metrique=nutrition.protein", headers=PAGE)
    assert chooser.status_code == 200 and 'href="/plans/nouveau"' in chooser.text
    # the families only show once a goal exists (see the report: a plan alone is hidden on an empty page)
    created = client.post(
        "/objectifs",
        json={"metric_key": "body.weight", "comparator": "at_most", "target": "85"},
        headers=HTMX,
    )
    assert created.status_code == 204
    page = client.get("/objectifs", headers=PAGE).text
    assert TEXT("goals.nutrition_plan_none") in page
    make_plan(client, name="Maintien")
    after = client.get("/objectifs", headers=PAGE).text
    assert "Maintien" in after and TEXT("goals.nutrition_plan_none") not in after


# --- exclusions


def test_exclusion_lifecycle_through_the_routes(client: TestClient, migrated_engine: Engine) -> None:
    food = lentils(migrated_engine)
    by_food = client.post("/exclusions", json={"food_id": str(food), "kind": "limited"}, headers=HTMX)
    assert by_food.status_code == 200 and "Lentilles" in by_food.text
    by_term = client.post("/exclusions", json={"term": "porc", "kind": "refused"}, headers=HTMX)
    assert by_term.status_code == 200 and "porc" in by_term.text
    assert count(migrated_engine, schema.food_exclusion) == 2
    page = client.get("/exclusions", headers=PAGE).text
    assert page.index(TEXT("exclusions.refused_heading")) < page.index("porc") < page.index("Lentilles")
    changed = client.patch("/exclusions/1", json={"kind": "refused"}, headers=HTMX)
    assert (
        changed.status_code == 200
        and TEXT("exclusions.changed", target="Lentilles", kind="refusé") in changed.text
    )
    removed = client.request("DELETE", "/exclusions/2", json={}, headers=HTMX)
    assert removed.status_code == 200 and TEXT("exclusions.removed", target="porc") in removed.text
    with migrated_engine.connect() as connection:
        rows = connection.execute(
            sa.select(schema.food_exclusion.c.deleted_at).order_by(schema.food_exclusion.c.id)
        ).all()
    assert [r.deleted_at is None for r in rows] == [True, False]
    assert client.request("DELETE", "/exclusions/2", json={}, headers=HTMX).status_code == 404


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"kind": "refused"}, "catalog.error.exclusion_target_required"),
        ({"term": "   ", "kind": "refused"}, "catalog.error.exclusion_target_required"),
        ({"term": "porc", "food_id": "1", "kind": "refused"}, "catalog.error.exclusion_target_both"),
        ({"term": "porc", "kind": "banned"}, "catalog.error.invalid_choice"),
        ({"term": "porc"}, None),
        ({"term": "x" * 61, "kind": "refused"}, "catalog.error.too_long"),
    ],
)
def test_invalid_exclusions_are_refused_200_and_nothing_written(
    client: TestClient, migrated_engine: Engine, body: dict[str, str], message: str | None
) -> None:
    lentils(migrated_engine)
    response = client.post("/exclusions", json=body, headers=HTMX)
    assert response.status_code == 200
    if message:
        assert TEXT(message, max=60) in response.text
    assert count(migrated_engine, schema.food_exclusion) == 0


def test_a_duplicate_exclusion_is_refused_by_food_and_by_term(
    client: TestClient, migrated_engine: Engine
) -> None:
    food = lentils(migrated_engine)
    for body in ({"food_id": str(food), "kind": "refused"}, {"term": "Porc", "kind": "refused"}):
        assert client.post("/exclusions", json=body, headers=HTMX).status_code == 200
    again = client.post("/exclusions", json={"food_id": str(food), "kind": "limited"}, headers=HTMX)
    assert TEXT("catalog.error.exclusion_taken") in again.text
    word = client.post("/exclusions", json={"term": " PORC ", "kind": "limited"}, headers=HTMX)
    assert TEXT("catalog.error.exclusion_taken") in word.text
    assert count(migrated_engine, schema.food_exclusion) == 2


def test_forged_food_ids(client: TestClient, migrated_engine: Engine) -> None:
    assert (
        client.post("/exclusions", json={"food_id": "999", "kind": "refused"}, headers=HTMX).status_code
        == 404
    )
    assert (
        client.post("/exclusions", json={"food_id": "abc", "kind": "refused"}, headers=HTMX).status_code
        == 422
    )
    assert (
        client.post(
            "/exclusions", json={"food_id": "99999999999999999999", "kind": "refused"}, headers=HTMX
        ).status_code
        == 404
    )
    assert count(migrated_engine, schema.food_exclusion) == 0


def test_a_bad_kind_on_patch_is_refused_and_the_kind_kept(client: TestClient) -> None:
    client.post("/exclusions", json={"term": "porc", "kind": "limited"}, headers=HTMX)
    refused = client.patch("/exclusions/1", json={"kind": "banned"}, headers=HTMX)
    assert refused.status_code == 200
    kept = client.get("/exclusions", headers=PAGE).text
    assert kept.index(TEXT("exclusions.limited_heading")) < kept.index("porc")  # still under « À limiter »


def test_exclusion_search_finds_foods_and_says_when_nothing_matches(
    client: TestClient, migrated_engine: Engine
) -> None:
    lentils(migrated_engine)
    found = client.get("/exclusions/recherche?q=lent", headers=HTMX).text
    assert "Lentilles" in found and TEXT("exclusions.refuse") in found
    assert "Lentilles" not in client.get("/exclusions/recherche?q=zzz", headers=HTMX).text
    assert client.get("/exclusions/recherche", headers=HTMX).status_code == 200
    assert client.get("/exclusions/recherche?q=" + "a" * 5000, headers=HTMX).status_code == 200
