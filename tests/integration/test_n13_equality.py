"""N13 (design note 2026-12-25, test plan): one maintenance number everywhere. The « Macros » week
equals the day view of the Énergie panel and the N8 goal balance for the same days; plus the edges
of the test plan the « Done when » tests leave out. Through the app (TestClient, fixed clock
Tuesday 2026-11-03, paired device)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_g1_done_when import NOW, PAGE, TODAY, USER, eat, flat, foods, goal, profile, weigh

from upkeep.domain.macros import MAINTENANCE, maintenance_total, running_gaps
from upkeep.services import exercises, food_log, goal_progress, nutrition_plans, sessions
from upkeep.services import macros as service
from upkeep.services.exercises import ExerciseForm
from upkeep.services.food_log import EntryInput, QuickInput
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import schema

MONDAY = date(2026, 10, 26)  # a whole past week
WEEK = f"/macros/semaine/{MONDAY}"
API = f"/api/macros/semaine/{MONDAY}"
THURSDAY = MONDAY + timedelta(days=3)


def week_day(offset: int) -> date:
    return MONDAY + timedelta(days=offset)


def run(engine: Engine, day: date) -> None:
    """A closed run of 8 km in one hour on `day`."""
    course = exercises.create(engine, USER, ExerciseForm("Course", "cardio", "gym", energy_method="per_km"))
    started = datetime.combine(day, time(10), tzinfo=UTC)
    session_id = sessions.start(engine, USER, None, "gym", started, UTC)
    row = sessions.pick(engine, USER, session_id, None, course).block
    assert row is not None
    values = {"duration": "60:00", "distance": "8"}
    sessions.confirm_set(engine, USER, session_id, row.id, "work", values, started)
    sessions.close(engine, USER, session_id, started + timedelta(hours=1))


def fill_week(engine: Engine, *, open_offset: int | None = None) -> None:
    """A profile, daily weights, a run on Thursday and one entry per day of the week, every day
    marked complete but `open_offset`."""
    profile(engine)
    weigh(engine, days=40)
    run(engine, THURSDAY)
    plain, _ = foods(engine)
    for offset in range(7):
        back = (TODAY - week_day(offset)).days
        eat(engine, plain, back, 1500 + 150 * offset, complete=offset != open_offset)


def goal_from_monday(client: TestClient, engine: Engine) -> None:
    goal(client)
    with engine.begin() as connection:
        connection.execute(sa.update(schema.goal).values(created_at=f"{MONDAY}T10:00:00Z"))


def text_of(client: TestClient, path: str) -> str:
    response = client.get(path, headers=PAGE)
    assert response.status_code == 200
    return flat(response.text).replace(" 000", "000")


def number(text: str) -> str:
    return re.sub(r"(?<=\d)[ \u202f\u00a0](?=\d{3})", "", text)


def maintenance_rows(client: TestClient) -> list[tuple[str, str]]:
    """(maintenance, balance) per day from the second table of the week « Énergie » section."""
    html = client.get(WEEK, headers=PAGE).text
    table = html.split('id="donnees-maintenance"', 1)[1].split("</table>", 1)[0]
    cells = re.findall(r'<td class="num">(.*?)</td>\s*<td class="num">(.*?)</td>', table, re.S)
    return [(number(flat(one)).strip(), number(flat(two)).strip()) for one, two in cells]


def test_the_week_equals_the_day_view_of_the_energy_panel(
    client: TestClient, migrated_engine: Engine
) -> None:
    fill_week(migrated_engine)
    rows = maintenance_rows(client)
    assert len(rows) == 7
    for offset, (maintenance, balance) in enumerate(rows):
        day_view = number(text_of(client, f"/nutrition/{week_day(offset)}"))
        panel = day_view.split("Dépense totale", 1)[1]
        assert panel.strip().startswith(maintenance), (offset, maintenance)
        assert f"Bilan {balance}" in panel, (offset, balance)
        assert balance in number(text_of(client, f"/macros/{week_day(offset)}"))
    assert rows[3][0] != rows[2][0]  # the run raises Thursday's maintenance


def test_the_week_equals_the_goal_balance_when_every_day_is_complete(
    client: TestClient, migrated_engine: Engine
) -> None:
    fill_week(migrated_engine)
    goal_from_monday(client, migrated_engine)
    found = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC)
    assert found is not None
    n8 = {point.local_date: point for point in found.balance.points}
    days = service.week_macros(migrated_engine, USER, MONDAY).days
    gaps = running_gaps("energy", days, MAINTENANCE)
    assert [item.gap for item in gaps] == [n8[item.local_date].day_kcal for item in gaps]
    total = maintenance_total(days)
    assert total.counted == 7 and total.balance == n8[week_day(6)].cumulative_kcal
    data = client.get(f"{API}/bilan?reference=maintenance").json()["series"]
    assert data[0]["values"] == [n8[week_day(n)].day_kcal for n in range(7)]
    assert data[1]["values"] == [n8[week_day(n)].cumulative_kcal for n in range(7)]


def test_an_open_day_counts_on_the_week_and_not_in_the_goal_balance(
    client: TestClient, migrated_engine: Engine
) -> None:
    fill_week(migrated_engine, open_offset=2)
    goal_from_monday(client, migrated_engine)
    found = goal_progress.goal_balance(migrated_engine, USER, 1, TODAY, UTC)
    assert found is not None
    n8 = {point.local_date: point.day_kcal for point in found.balance.points}
    gaps = running_gaps("energy", service.week_macros(migrated_engine, USER, MONDAY).days, MAINTENANCE)
    assert week_day(2) not in n8 and gaps[2].gap is not None and gaps[2].open
    assert all(item.gap == n8[item.local_date] for item in gaps if item.local_date != week_day(2))
    bars = client.get(f"{API}/bilan?reference=maintenance").json()["series"][0]
    assert bars["open"] == [offset == 2 for offset in range(7)]


def quick(engine: Engine, day: date, energy: str) -> None:
    item = QuickInput("lunch", None, {"energy": energy})
    food_log.add_quick(engine, USER, day, item, NOW, TODAY)


def test_days_before_the_first_weight_are_named_and_dashed(
    client: TestClient, migrated_engine: Engine
) -> None:
    profile(migrated_engine)
    weigh(migrated_engine, days=(TODAY - THURSDAY).days + 1)  # weights from Thursday on
    quick(migrated_engine, MONDAY, "1800")
    quick(migrated_engine, THURSDAY, "1800")
    rows = maintenance_rows(client)
    assert rows[:3] == [("—", "—")] * 3 and rows[3][0] != "—" and rows[4][1] == "—"
    html = text_of(client, WEEK)
    assert "Sans maintenance (poids ou profil manquant) : lun." in html
    assert "Sur 1 jour avec saisie et maintenance" in html
    data = client.get(f"{API}/bilan?reference=maintenance").json()["series"][0]["values"]
    assert data[:3] == [None] * 3 and data[3] is not None and data[4:] == [None] * 3
    energy = client.get(f"{API}?nutriment=energy").json()["series"][3]["values"]
    assert energy[:3] == [None] * 3 and None not in energy[3:]
    assert "Sans maintenance (poids ou profil manquant)" in text_of(client, f"/macros/{MONDAY}")


def test_a_bad_reference_falls_back_on_the_page_and_is_a_404_in_json(
    client: TestClient, migrated_engine: Engine
) -> None:
    fill_week(migrated_engine)  # no plan: maintenance only
    for query in ("?reference=autre", "?reference=", ""):
        html = client.get(WEEK + query, headers=PAGE)
        assert html.status_code == 200
        assert f'data-chart-src="{API}/bilan?reference=maintenance"' in html.text, query
    for query in ("?reference=autre", "?reference=", "?reference=target", "?reference=Maintenance"):
        assert client.get(f"{API}/bilan{query}").status_code == 404, query


def test_without_any_weight_the_maintenance_json_is_empty_not_an_error(
    client: TestClient, migrated_engine: Engine
) -> None:
    quick(migrated_engine, MONDAY, "1800")
    response = client.get(f"{API}/bilan?reference=maintenance")
    assert response.status_code == 200
    bars, sums = response.json()["series"]
    assert bars["values"] == sums["values"] == [None] * 7
    html = client.get(f"{WEEK}?reference=maintenance", headers=PAGE).text
    assert "data-chart-src" in html and "bilan?reference=maintenance" not in html


def test_the_day_line_without_a_plan_and_with_a_partial_energy(
    client: TestClient, migrated_engine: Engine
) -> None:
    profile(migrated_engine)
    weigh(migrated_engine, days=40)
    assert "Maintenance : " in text_of(client, f"/macros/{MONDAY}")
    assert "déficit" not in text_of(client, f"/macros/{MONDAY}")  # no entry: the amount alone
    with migrated_engine.begin() as connection:
        mystery = connection.execute(
            sa.insert(schema.food).values(
                user_id=USER, name="Mystery", source="manual", created_at="2026-11-03T00:00:00Z"
            )
        ).inserted_primary_key[0]
    quick(migrated_engine, MONDAY, "1800")
    item = EntryInput("lunch", int(mystery), grams="100", precision="weighed")
    food_log.add_entries(migrated_engine, USER, MONDAY, [item], NOW, TODAY)
    html = number(text_of(client, f"/macros/{MONDAY}"))
    assert re.search(r"Maintenance : \d+ kcal · déficit de \d+ kcal partiel", html), html


@pytest.mark.parametrize("day", [MONDAY, TODAY])
def test_the_exercise_note_is_on_the_current_week_only(
    client: TestClient, migrated_engine: Engine, day: date
) -> None:
    fill_week(migrated_engine)
    quick(migrated_engine, day, "1800")
    nutrition_plans.create(migrated_engine, USER, PlanForm(None, "2026-10-01", None, {"energy": "2000"}), NOW)
    form_day = day - timedelta(days=day.weekday())
    html = text_of(client, f"/macros/semaine/{form_day}")
    note = "les jours à venir sont comptés sans exercice"
    assert (note in html) is (day == TODAY)


def test_today_counts_its_exercise_and_a_coming_day_none(migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine, days=40)
    run(migrated_engine, TODAY)
    days = service.week_macros(migrated_engine, USER, TODAY - timedelta(days=1)).days
    today, coming, later = days[1], days[2], days[6]
    assert today.expenditure is not None and coming.expenditure is not None
    assert today.expenditure > coming.expenditure == later.expenditure
    assert running_gaps("energy", days, MAINTENANCE)[2].gap is None
