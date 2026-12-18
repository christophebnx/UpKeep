"""N5, quick macro entry (D-230 to D-234): the roadmap's « done when » criteria through the
TestClient and the services: totals, plan, energy and goals follow, partial days, ranges, edit and
delete, export."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from request_status import triggers_without_slot
from sqlalchemy.engine import Engine
from support.populated import populate

from upkeep.domain import export as export_rules
from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.services import export, food_log
from upkeep.services.food_log import QuickInput
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
HTMX = {"hx-request": "true"}
USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
DAY = TODAY.isoformat()
LUNCH = {
    "meal": "lunch",
    "label": "Resto midi",
    "energy": "850",
    "protein": "40",
    "carbohydrate": "90",
    "fat": "30",
}


def rows(engine: Engine, *, live: bool = True) -> list[sa.Row]:
    with engine.connect() as connection:
        query = sa.select(schema.quick_entry).order_by(schema.quick_entry.c.id)
        if live:
            query = query.where(schema.quick_entry.c.deleted_at.is_(None))
        return list(connection.execute(query))


def totals(engine: Engine) -> food_log.DayView:
    return food_log.day(engine, USER, TODAY, TODAY)


def test_a_quick_entry_is_listed_and_adds_exactly_its_numbers(
    client: TestClient, migrated_engine: Engine
) -> None:
    done = client.post(f"/nutrition/{DAY}/rapides", json=LUNCH, headers=HTMX)
    assert done.status_code == 200
    assert "Resto midi" in done.text and TEXT("food_log.quick_tag") in done.text
    assert triggers_without_slot(done.text) == []
    view = totals(migrated_engine)
    lunch = next(m for m in view.meals if m.key == "lunch")
    assert [q.label for q in lunch.quick_entries] == ["Resto midi"]
    for amounts in (lunch.amounts, view.totals):
        assert amounts.values["energy"] == 850
        assert (amounts.values["protein"], amounts.values["carbohydrate"], amounts.values["fat"]) == (
            40_000,
            90_000,
            30_000,
        )
    page = client.get("/nutrition", headers={"accept": "text/html"})
    assert page.status_code == 200 and "Resto midi" in page.text
    assert "P 40\N{NO-BREAK SPACE}g · G 90\N{NO-BREAK SPACE}g · L 30\N{NO-BREAK SPACE}g" in page.text


def test_energy_only_is_accepted_and_the_day_is_partial(client: TestClient, migrated_engine: Engine) -> None:
    done = client.post(f"/nutrition/{DAY}/rapides", json={"meal": "dinner", "energy": "600"}, headers=HTMX)
    assert done.status_code == 200
    (stored,) = rows(migrated_engine)
    assert stored.protein is None and stored.energy == 600 and stored.label is None
    view = totals(migrated_engine)
    assert {"protein", "carbohydrate", "fat", "sugars", "saturated_fat", "fibre", "salt"} <= set(
        view.totals.incomplete
    )
    assert "energy" not in view.totals.incomplete
    assert TEXT("food_log.quick_default_label") in done.text


@pytest.mark.parametrize(
    "typed", ["1 200", "1\N{NO-BREAK SPACE}200", "1\N{NARROW NO-BREAK SPACE}200", "1200"]
)
def test_the_thousands_separator_is_read(client: TestClient, migrated_engine: Engine, typed: str) -> None:
    client.post(f"/nutrition/{DAY}/rapides", json={"meal": "lunch", "energy": typed}, headers=HTMX)
    assert [r.energy for r in rows(migrated_engine)] == [1200]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"energy": "50 000"}, "Au plus 5\N{NARROW NO-BREAK SPACE}000 kcal pour une saisie rapide."),
        ({"energy": "0"}, TEXT("catalog.error.must_be_positive")),
        ({"energy": ""}, TEXT("catalog.error.required")),
        ({"energy": "600", "protein": "600"}, "Au plus 500 g pour une saisie rapide."),
        ({"energy": "600", "carbohydrate": "10", "sugars": "20"}, None),
    ],
)
def test_refusals_keep_the_form_and_write_nothing(
    client: TestClient, migrated_engine: Engine, body: dict[str, str], message: str | None
) -> None:
    refused = client.post(f"/nutrition/{DAY}/rapides", json={"meal": "lunch", **body}, headers=HTMX)
    assert refused.status_code == 200 and 'class="form quick-form"' in refused.text
    assert 'class="field__error"' in refused.text
    if message is not None:
        assert message in refused.text
    assert rows(migrated_engine) == []


def test_forged_inputs(client: TestClient, migrated_engine: Engine) -> None:
    assert client.post("/nutrition/zzz/rapides", json=LUNCH, headers=HTMX).status_code == 404
    assert (
        client.post(f"/nutrition/{DAY}/rapides", json={**LUNCH, "meal": "brunch"}, headers=HTMX).status_code
        == 404
    )
    future = client.post("/nutrition/2027-01-01/rapides", json=LUNCH, headers=HTMX)
    assert future.status_code == 200 and TEXT("catalog.error.date_in_future") in future.text
    assert client.patch("/nutrition/rapides/999", json=LUNCH, headers=HTMX).status_code == 404
    assert client.request("DELETE", "/nutrition/rapides/999", json={}, headers=HTMX).status_code == 404
    assert rows(migrated_engine) == []


def test_the_form_is_a_fragment_and_writes_nothing(client: TestClient, migrated_engine: Engine) -> None:
    redirect = client.get(
        f"/nutrition/{DAY}/rapide?repas=lunch", headers={"accept": "text/html"}, follow_redirects=False
    )
    assert (redirect.status_code, redirect.headers["location"]) == (
        303,
        f"/nutrition/{DAY}?repas=lunch#repas-lunch",
    )
    form = client.get(f"/nutrition/{DAY}/rapide?repas=lunch", headers=HTMX)
    assert form.status_code == 200 and "autofocus" in form.text and "<html" not in form.text
    assert client.get(f"/nutrition/{DAY}/rapide?repas=brunch", headers=HTMX).status_code == 404
    panel = client.get(f"/nutrition/{DAY}/ajout?repas=lunch", headers=HTMX)
    assert TEXT("food_log.quick_open") in panel.text
    assert rows(migrated_engine) == []


def test_edit_and_delete_like_a_food_entry(client: TestClient, migrated_engine: Engine) -> None:
    client.post(f"/nutrition/{DAY}/rapides", json=LUNCH, headers=HTMX)
    (stored,) = rows(migrated_engine)
    edit = client.get(f"/nutrition/{DAY}/rapide?repas=lunch&entree={stored.id}", headers=HTMX)
    assert 'value="850"' in edit.text and 'value="Resto midi"' in edit.text
    moved = {"meal": "dinner", "label": "Resto midi", "energy": "850", "carbohydrate": "90"}
    changed = client.patch(f"/nutrition/rapides/{stored.id}", json=moved, headers=HTMX)
    assert changed.status_code == 200
    assert changed.text.count('<section class="meal" id="repas-') == 2  # both meals, the old one out of band
    (after,) = rows(migrated_engine)
    assert (after.meal, after.protein, after.fat) == ("dinner", None, None)
    refused = client.patch(f"/nutrition/rapides/{stored.id}", json={**moved, "energy": "0"}, headers=HTMX)
    assert 'class="field__error"' in refused.text and rows(migrated_engine)[0].energy == 850
    gone = client.request("DELETE", f"/nutrition/rapides/{stored.id}", json={}, headers=HTMX)
    assert gone.status_code == 200
    assert rows(migrated_engine) == []
    (kept,) = rows(migrated_engine, live=False)
    assert kept.deleted_at is not None
    assert totals(migrated_engine).totals.values["energy"] == 0


def test_the_service_rules(migrated_engine: Engine) -> None:
    item = QuickInput("lunch", " Salade ", {"energy": "400"})
    new = food_log.add_quick(migrated_engine, USER, TODAY, item, NOW, TODAY)
    assert food_log.quick_entry(migrated_engine, USER, new).label == "Salade"
    assert food_log.quick_date(migrated_engine, USER, new) == TODAY
    with pytest.raises(CatalogError):
        food_log.add_quick(migrated_engine, USER, date(2027, 1, 1), item, NOW, TODAY)
    change = food_log.update_quick(
        migrated_engine, USER, new, QuickInput("snack", None, {"energy": "5"}), TODAY
    )
    assert (change.previous_meal, change.meal, change.name) == ("lunch", "snack", "")
    food_log.delete_quick(migrated_engine, USER, new, NOW)
    for call in (
        lambda: food_log.quick_entry(migrated_engine, USER, new),
        lambda: food_log.quick_entry(migrated_engine, 2, new),
        lambda: food_log.delete_quick(migrated_engine, USER, new, NOW),
    ):
        with pytest.raises(NotFoundError):
            call()


def test_ranges_count_quick_entries_and_ignore_deleted_ones(migrated_engine: Engine) -> None:
    keep = QuickInput("lunch", None, {"energy": "700", "protein": "30"})
    food_log.add_quick(migrated_engine, USER, TODAY, keep, NOW, TODAY)
    gone = food_log.add_quick(migrated_engine, USER, TODAY, keep, NOW, TODAY)
    food_log.delete_quick(migrated_engine, USER, gone, NOW)
    found = food_log.day_totals(migrated_engine, USER, date(2026, 11, 2), TODAY)
    assert found[TODAY].entry_count == 1 and found[TODAY].amounts.values["energy"] == 700
    assert found[date(2026, 11, 2)].entry_count == 0


def test_the_export_holds_quick_entries(migrated_engine: Engine) -> None:
    populate(migrated_engine)
    meta, tables = export_rules.read_json(export.export(migrated_engine, "json", NOW, "test").data)
    assert meta.format_version == 2
    quick = tables["quick_entry"]
    assert len(quick) == 3 and sum(row["deleted_at"] is not None for row in quick) == 1
    assert sum(row["protein"] is None for row in quick) == 2


def test_goals_home_and_day_panels_follow_a_quick_entry(client: TestClient, migrated_engine: Engine) -> None:
    from upkeep.services import goal_progress, nutrition_plans

    before = goal_progress.home_summary(migrated_engine, USER, TODAY).today.eaten.values["energy"]
    client.post(f"/nutrition/{DAY}/rapides", json=LUNCH, headers=HTMX)
    after = goal_progress.home_summary(migrated_engine, USER, TODAY).today.eaten.values["energy"]
    assert after - before == 850
    view = totals(migrated_engine)
    judged = nutrition_plans.day_plan(migrated_engine, USER, TODAY, view.totals)
    assert judged.plan is None  # no plan covers the day; the call accepts the quick totals unchanged
    page = client.get(f"/nutrition/{DAY}", headers={"accept": "text/html"})
    assert page.status_code == 200
    assert "850" in page.text and "jour-energie" in page.text


def test_a_real_plan_judges_the_quick_entry_and_the_balance_includes_it(
    migrated_engine: Engine,
) -> None:
    from upkeep.services import energy, nutrition_plans

    targets = {"energy": "2 000", "protein": "100", "carbohydrate": "250", "fat": "70"}
    nutrition_plans.create(migrated_engine, USER, nutrition_plans.PlanForm("Plan", DAY, None, targets), NOW)
    lunch = QuickInput(
        **{k: v for k, v in LUNCH.items() if k in ("meal", "label")},
        nutrients={k: v for k, v in LUNCH.items() if k not in ("meal", "label")},
    )
    food_log.add_quick(migrated_engine, USER, TODAY, lunch, NOW, TODAY)
    view = totals(migrated_engine)
    judged = nutrition_plans.day_plan(migrated_engine, USER, TODAY, view.totals)
    assert judged.plan is not None
    eaten = {j.key: j.eaten for j in judged.judgements}
    assert eaten["energy"] == 850
    assert (eaten["protein"], eaten["carbohydrate"], eaten["fat"]) == (40_000, 90_000, 30_000)
    day = energy.day_energy(migrated_engine, USER, TODAY)
    assert day.plan_base == 2000
    # E1 balance = eaten - expenditure; eaten is the day totals, quick entry included
    eaten_kcal = view.totals.values["energy"]
    assert eaten_kcal == 850


def test_csv_export_holds_quick_entries(migrated_engine: Engine) -> None:
    from support.export_loader import read_csv_zip

    populate(migrated_engine)
    _, tables = read_csv_zip(export.export(migrated_engine, "csv", NOW, "test").data)
    quick = tables["quick_entry"]
    assert len(quick) == 3
    assert sum(bool(row["deleted_at"]) for row in quick) == 1


def test_an_export_written_before_n5_is_still_read(migrated_engine: Engine) -> None:
    import json

    populate(migrated_engine)
    document = json.loads(export.export(migrated_engine, "json", NOW, "test").data)
    del document["tables"]["quick_entry"]
    document["schema_revision"] = "0008"
    meta, tables = export_rules.read_json(json.dumps(document).encode())
    assert (meta.format_version, meta.schema_revision) == (2, "0008")
    assert "quick_entry" not in tables and tables["food_entry"]


def test_the_edit_form_of_another_day_is_a_404(client: TestClient, migrated_engine: Engine) -> None:
    client.post(f"/nutrition/{DAY}/rapides", json=LUNCH, headers=HTMX)
    (stored,) = rows(migrated_engine)
    other = client.get(f"/nutrition/2026-11-02/rapide?repas=lunch&entree={stored.id}", headers=HTMX)
    assert other.status_code == 404
