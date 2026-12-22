"""N9 « Done when » (D-350 to D-355) through the app (TestClient, fixed clock 2026-11-03, paired
device): logging a saved set at 1, 0,5 and 2 adds a quick entry with the right totals; day totals,
the macros page and chart (N7), the energy panel and the goal balance (N8) count it exactly like a
quick entry typed by hand; editing or archiving the set afterwards moves none of them."""

from __future__ import annotations

from datetime import UTC

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_g1_done_when import HTMX, NOW, PAGE, TODAY, USER, day_n, flat, goal, plan, profile, weigh

from upkeep.services import energy, food_log, goal_progress, macro_sets, macros, nutrition_days
from upkeep.services.food_log import QuickInput
from upkeep.services.macro_sets import MacroSetForm
from upkeep.storage import schema

SEP = "\u202f"
NBSP = "\u00a0"
FULL = {"energy": "1100", "protein": "45", "carbohydrate": "120,5", "fat": "50", "salt": "2,3"}
EVERY = {"energy": "2200", "protein": "90", "carbohydrate": "241", "fat": "100", "salt": "4,6"}


def _set(engine: Engine, nutrients: dict[str, str] = FULL) -> int:
    return macro_sets.create(engine, USER, MacroSetForm("Pizza 4 fromages", nutrients), NOW)


def _entries(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.quick_entry).order_by(schema.quick_entry.c.id)))


def _post(client: TestClient, set_id: int, count: str, day: str = TODAY.isoformat()) -> None:
    body = {"meal": "lunch", "macro_set_id": set_id, "count": count}
    done = client.post(f"/nutrition/{day}/plats", json=body, headers=HTMX)
    assert done.status_code == 200, done.text


def test_logging_at_1_half_and_2_stores_the_exact_facts_and_raises_the_totals(
    client: TestClient, migrated_engine: Engine
) -> None:
    set_id = _set(migrated_engine)
    expected = [
        ("1", 100, 1100, 45_000, 120_500, 50_000, 2300),
        ("0,5", 50, 550, 22_500, 60_250, 25_000, 1150),
        ("2", 200, 2200, 90_000, 241_000, 100_000, 4600),
    ]
    energy_sum = 0
    for count, hundredths, kcal, protein, carbs, fat, salt in expected:
        _post(client, set_id, count)
        energy_sum += kcal
        row = _entries(migrated_engine)[-1]
        assert (row.label, row.macro_set_id, row.macro_set_count) == ("Pizza 4 fromages", set_id, hundredths)
        got = (row.energy, row.protein, row.carbohydrate, row.fat, row.salt)
        assert got == (kcal, protein, carbs, fat, salt)
        assert row.sugars is None and row.fibre is None
        view = food_log.day(migrated_engine, USER, TODAY, TODAY)
        lunch = next(m for m in view.meals if m.key == "lunch")
        assert lunch.amounts.values["energy"] == view.totals.values["energy"] == energy_sum
    assert view.totals.values["protein"] == 45_000 + 22_500 + 90_000
    assert "sugars" in view.totals.incomplete  # unknown stays unknown: the day is partial
    page = flat(client.get("/nutrition", headers=PAGE).text)
    assert "3 850 kcal" in page
    assert "2 \u00d7 Pizza 4 fromages" in page and "0,5 \u00d7 Pizza 4 fromages" in page


def test_the_announcement_and_the_one_tap_chip(client: TestClient, migrated_engine: Engine) -> None:
    set_id = _set(migrated_engine)
    done = client.post(
        f"/nutrition/{TODAY.isoformat()}/plats",
        json={"meal": "lunch", "macro_set_id": str(set_id), "count": "2"},
        headers=HTMX,
    )
    text = done.text.replace(NBSP, " ").replace(SEP, " ")
    assert "Plat ajouté : 2 \u00d7 Pizza 4 fromages, 2 200 kcal, déjeuner." in text
    panel = client.get(f"/nutrition/{TODAY.isoformat()}/recherche?repas=dinner&q=", headers=HTMX).text
    assert 'name="count" value="1"' in panel and "Ajouter 1 \u00d7 Pizza 4 fromages au dîner" in panel


def _setup_days(client: TestClient, engine: Engine) -> None:
    """Days 1..3 back log the set twice, days 4..6 a quick entry of the same numbers; all complete."""
    profile(engine)
    weigh(engine)
    plan(engine, {"energy": "2500", "protein": "150"})
    goal(client)
    started = f"{day_n(10).isoformat()}T10:00:00Z"
    with engine.begin() as connection:
        connection.execute(sa.update(schema.goal).values(created_at=started))
    set_id = _set(engine)
    for back in (1, 2, 3):
        food_log.log_set(engine, USER, day_n(back), set_id, "lunch", "2", NOW, TODAY)
    for back in (4, 5, 6):
        item = QuickInput("lunch", "Pizza 4 fromages", EVERY)
        food_log.add_quick(engine, USER, day_n(back), item, NOW, TODAY)
    for back in range(1, 7):
        food_log.set_complete(engine, USER, day_n(back), True, NOW, TODAY)


def _snapshot(engine: Engine, client: TestClient, back: int) -> dict[str, object]:
    day = day_n(back)
    totals = food_log.day_totals(engine, USER, day, day)[day]
    found = nutrition_days.nutrition_day(engine, USER, day)
    macro = macros.day_macros(engine, USER, day).day
    chart = client.get(f"/api/macros/jour/{day.isoformat()}").json()
    panel = energy.day_energy(engine, USER, day)
    return {
        "totals": dict(totals.amounts.values),
        "incomplete": sorted(totals.amounts.incomplete),
        "judged": found.judgements,
        "eaten": dict(macro.eaten.values) if macro.eaten else None,
        "texts": chart["series"][0]["texts"],
        "values": chart["series"][0]["values"],
        "expenditure": panel.expenditure,
    }


def test_totals_macros_energy_and_balance_count_a_set_like_a_quick_entry(
    client: TestClient, migrated_engine: Engine
) -> None:
    _setup_days(client, migrated_engine)
    by_set = _snapshot(migrated_engine, client, 1)
    by_hand = _snapshot(migrated_engine, client, 4)
    assert by_set == by_hand
    assert by_set["totals"]["energy"] == 2200 and by_set["eaten"]["energy"] == 2200
    assert any("2\u202f200" in (t or "") for t in by_set["texts"])
    balance = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC)
    assert balance is not None
    rows = {row.local_date: row for row in balance.rows}
    for back in range(1, 7):
        row = rows[day_n(back)]
        assert row.eaten_kcal == 2200 and row.point is not None
        assert row.point.day_kcal == 2200 - row.expenditure
    assert balance.balance.counted == 6
    page_set = flat(client.get(f"/nutrition/{day_n(1).isoformat()}", headers=PAGE).text)
    page_hand = flat(client.get(f"/nutrition/{day_n(4).isoformat()}", headers=PAGE).text)
    for key in ("Dépense totale", "Reste", "Bilan"):
        assert (key in page_set) == (key in page_hand)


def test_editing_or_archiving_the_set_leaves_every_past_number_unchanged(
    client: TestClient, migrated_engine: Engine
) -> None:
    _setup_days(client, migrated_engine)
    before = [_snapshot(migrated_engine, client, back) for back in (1, 2, 3)]
    balance = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC)
    assert balance is not None
    counted = balance.balance.counted
    cumulative = [r.point.cumulative_kcal for r in balance.rows if r.point]
    macro_sets.update(migrated_engine, USER, 1, MacroSetForm("Autre", {"energy": "10"}))
    macro_sets.set_archived(migrated_engine, USER, 1, NOW)
    assert [_snapshot(migrated_engine, client, back) for back in (1, 2, 3)] == before
    after = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC)
    assert after is not None and after.balance.counted == counted
    assert [r.point.cumulative_kcal for r in after.rows if r.point] == cumulative


def test_a_deleted_logged_set_leaves_the_totals(client: TestClient, migrated_engine: Engine) -> None:
    set_id = _set(migrated_engine)
    change = food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", "1", NOW, TODAY)
    food_log.delete_quick(migrated_engine, USER, change.entry_id, NOW)
    view = food_log.day(migrated_engine, USER, TODAY, TODAY)
    assert view.totals.values.get("energy", 0) == 0
    assert len(_entries(migrated_engine)) == 1  # soft deleted
