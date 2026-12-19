"""Roadmap N8 « Done when » through the app (TestClient, fixed clock 2026-11-03, paired device): a goal
started four weeks ago with 20 complete days at -700 kcal shows « -14 000 kcal ≈ -1,8 kg » and the
chart JSON carries the cumulative estimate and the measured weight; incomplete days and days without
energy data are excluded and counted; no entries is an empty state; the numbers equal each day's
energy panel (one computation); plus the edges the basics miss (surplus, closed goal, body fat, girth,
unknown goal)."""

from __future__ import annotations

from datetime import UTC

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_g1_done_when import HTMX, NOW, PAGE, TODAY, USER, day_n, eat, flat, foods, goal, profile, weigh

from upkeep.services import body, energy, food_log, goal_progress
from upkeep.services.body import MeasurementForm
from upkeep.services.food_log import EntryInput
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.display import Display
from upkeep.web.locale import load_catalog

CATALOGUE = load_catalog(CATALOG)
TEXT = CATALOGUE.text
SHOW = Display(CATALOGUE)
MINUS = "\u2212"
UTC_TZ = UTC


def _start(engine: Engine, back: int, goal_id: int = 1) -> None:
    started = f"{day_n(back).isoformat()}T10:00:00Z"
    with engine.begin() as connection:
        connection.execute(
            sa.update(schema.goal).where(schema.goal.c.id == goal_id).values(created_at=started)
        )


def _spent(engine: Engine, back: int) -> int:
    value = energy.day_energy(engine, USER, day_n(back)).expenditure
    assert value is not None
    return value


def _unknown_energy_food(engine: Engine) -> int:
    with engine.begin() as connection:
        return int(
            connection.execute(
                sa.insert(schema.food).values(
                    user_id=USER, name="Mystery", source="manual", created_at="2026-11-03T00:00:00Z"
                )
            ).inserted_primary_key[0]
        )


def _scenario(client: TestClient, engine: Engine, delta: int = -700) -> None:
    """Goal started 28 days ago: days 1..20 back complete at `delta`, 21..23 incomplete with entries,
    24 complete with an unknown energy, 25..28 empty and not complete; today untouched."""
    profile(engine)
    weigh(engine, days=40)
    plain, _ = foods(engine)
    mystery = _unknown_energy_food(engine)
    goal(client)
    _start(engine, 28)
    for back in range(1, 21):
        eat(engine, plain, back, _spent(engine, back) + delta)
    for back in (21, 22, 23):
        eat(engine, plain, back, 1500, complete=False)
    item = EntryInput("lunch", mystery, grams="100", precision="weighed")
    food_log.add_entries(engine, USER, day_n(24), [item], NOW, TODAY)
    food_log.set_complete(engine, USER, day_n(24), True, NOW, TODAY)


def test_twenty_complete_days_at_minus_700_show_the_cumulative_estimate(
    client: TestClient, migrated_engine: Engine
) -> None:
    _scenario(client, migrated_engine)
    page = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert f"{MINUS}14 000 kcal \u2248 {MINUS}1,8 kg" in page
    assert "sur 20 jours comptés" in page
    assert 'data-chart-src="/api/objectifs/1/bilan"' in client.get("/objectifs/1", headers=PAGE).text
    data = client.get("/api/objectifs/1/bilan").json()
    assert len(data["labels"]) == 28  # every day of the range, today left out
    estimate, weight = data["series"][0], data["series"][1]
    assert estimate["gaps"] is True and "gaps" not in weight
    counted = [value for value in estimate["values"] if value is not None]
    assert len(counted) == 20 and counted[-1] == pytest.approx(-1.8)
    assert counted == sorted(counted, reverse=True)  # a steady deficit only goes down
    assert estimate["values"][:8] == [None] * 8  # the eight uncounted days come first (oldest)
    assert any(value is not None for value in weight["values"])
    assert data["unit"] == "kg"


def test_incomplete_days_and_missing_energy_are_excluded_and_counted(
    client: TestClient, migrated_engine: Engine
) -> None:
    _scenario(client, migrated_engine)
    page = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert "8 jours non comptés : 7 non marqués complets, 1 énergie partielle." in page
    summary = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC_TZ)
    assert summary is not None
    assert summary.balance.uncounted == {"incomplete": 7, "no_intake": 1}
    assert summary.balance.counted == 20 and summary.balance.uncounted_total == 8


def test_no_entries_is_an_empty_state(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    goal(client)
    _start(migrated_engine, 10)
    html = client.get("/objectifs/1", headers=PAGE).text
    assert TEXT("goal.balance.empty") in html
    assert "data-chart-src" not in html and "chart-data" not in html
    assert "Déficit cumulé" not in html and "Excédent cumulé" not in html


@pytest.mark.parametrize("delta", [-700, 450])
def test_every_counted_day_equals_its_energy_panel(
    client: TestClient, migrated_engine: Engine, delta: int
) -> None:
    _scenario(client, migrated_engine, delta)
    found = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC_TZ)
    assert found is not None and found.balance.counted == 20
    running = 0
    for row in reversed(found.rows):
        if row.point is None:
            continue
        panel = energy.day_energy(migrated_engine, USER, row.local_date)
        assert row.expenditure == panel.expenditure
        assert row.point.day_kcal == row.eaten_kcal - panel.expenditure == delta
        running += row.point.day_kcal
        assert row.point.cumulative_kcal == running
    day_page = flat(client.get(f"/nutrition/{day_n(5).isoformat()}", headers=PAGE).text)
    spent = _spent(migrated_engine, 5)
    assert f"Dépense totale {SHOW.kcal(spent)}".replace("\u00a0", " ").replace("\u202f", " ") in day_page
    assert SHOW.balance_text(delta).replace("\u00a0", " ").replace("\u202f", " ") in day_page
    table = flat(client.get("/objectifs/1", headers=PAGE).text)
    cell = SHOW.signed_kcal(delta).replace("\u00a0", " ").replace("\u202f", " ")
    assert cell in table


# --- edges


def test_a_surplus_reads_as_an_excess_with_a_plus_sign(client: TestClient, migrated_engine: Engine) -> None:
    _scenario(client, migrated_engine, 150)
    page = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert "Excédent cumulé : +3 000 kcal \u2248 +0,4 kg de gras estimé" in page
    data = client.get("/api/objectifs/1/bilan").json()
    assert [v for v in data["series"][0]["values"] if v is not None][-1] == pytest.approx(0.4)


def test_a_closed_goal_ends_at_its_status_date(client: TestClient, migrated_engine: Engine) -> None:
    _scenario(client, migrated_engine)
    closed = f"{day_n(10).isoformat()}T12:00:00Z"
    assert client.patch("/objectifs/1/statut", json={"status": "abandoned"}, headers=HTMX).status_code == 200
    with migrated_engine.begin() as connection:
        connection.execute(sa.update(schema.goal).values(status_changed_at=closed))
    found = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC_TZ)
    assert found is not None and found.last == day_n(10)
    assert found.rows[0].local_date == day_n(10) and found.balance.counted == 11
    assert len(client.get("/api/objectifs/1/bilan").json()["labels"]) == 19


def test_a_goal_created_today_has_an_empty_range(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    goal(client)
    _start(migrated_engine, 0)
    found = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC_TZ)
    assert found is not None and found.last is None and found.rows == ()
    data = client.get("/api/objectifs/1/bilan").json()
    assert data["labels"] == [] and data["series"] == []


def test_a_body_fat_goal_shows_the_fat_mass_change(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine, days=40)
    for back, value in ((30, "31"), (12, "30"), (2, "28")):
        form = MeasurementForm(value, day_n(back).isoformat())
        body.create(migrated_engine, USER, "body.body_fat", form, TODAY.isoformat(), NOW)
    plain, _ = foods(migrated_engine)
    goal(client, "body.body_fat", comparator="at_most", target="20")
    _start(migrated_engine, 20)
    for back in range(1, 6):
        eat(migrated_engine, plain, back, _spent(migrated_engine, back) - 500)
    html = client.get("/objectifs/1", headers=PAGE).text
    page = flat(html)
    assert "Déficit cumulé" in page and TEXT("goal.balance.row_fat") in page
    assert TEXT("goal.balance.col.fat").replace("\u00a0", " ") in page
    data = client.get("/api/objectifs/1/bilan").json()
    assert [item["label"] for item in data["series"]] == ["Estimé", "Poids mesuré", "Masse grasse"]


def test_a_girth_goal_has_no_section_and_no_chart(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    goal(client, "body.waist", comparator="at_most", target="80")
    assert "objectif-bilan" not in client.get("/objectifs/1", headers=PAGE).text
    assert client.get("/api/objectifs/1/bilan").status_code == 404


@pytest.mark.parametrize("path", ["/api/objectifs/99/bilan", "/api/objectifs/0/bilan"])
def test_an_unknown_goal_is_a_404_on_the_api_and_the_page(client: TestClient, path: str) -> None:
    assert client.get(path).status_code in (404, 422)
    assert client.get("/objectifs/99", headers=PAGE).status_code == 404


def test_a_deleted_goal_is_a_404_on_the_api(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    goal(client)
    assert client.get("/api/objectifs/1/bilan").status_code == 200
    with migrated_engine.begin() as connection:
        connection.execute(sa.update(schema.goal).values(deleted_at="2026-11-03T00:00:00Z"))
    assert client.get("/api/objectifs/1/bilan").status_code == 404


def test_the_api_needs_a_paired_device(client: TestClient, migrated_engine: Engine) -> None:
    del migrated_engine
    anonymous = TestClient(client.app)
    assert anonymous.get("/api/objectifs/1/bilan").status_code in (401, 403, 404)


def test_the_balance_never_stores_anything(client: TestClient, migrated_engine: Engine) -> None:
    _scenario(client, migrated_engine)
    before = _row_counts(migrated_engine)
    client.get("/objectifs/1", headers=PAGE)
    client.get("/api/objectifs/1/bilan")
    assert _row_counts(migrated_engine) == before


def _row_counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table.name: connection.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
            for table in schema.metadata.sorted_tables
        }
