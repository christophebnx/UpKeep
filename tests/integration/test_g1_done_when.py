"""Roadmap G1 « Done when » through the app (TestClient, fixed clock 2026-11-03, paired device):
the « 85 kg » ETA range and its reliability, « 10 km en 1 h », « développé couché 100 kg »
(measured vs estimated), nutrition adherence, the home summary, and nothing stored."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from support.catalog import build_catalog

from upkeep.services import body, food_log, goal_progress, nutrition_plans, sessions
from upkeep.services.body import MeasurementForm
from upkeep.services.food_log import EntryInput
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
USER = 1
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
NBSP = "\u00a0"
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)


def flat(html: str) -> str:
    """The text of the main area, tags removed, whitespace collapsed, no-break spaces plain."""
    main = html.split("<main", 1)[-1]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", main)).replace(NBSP, " ").replace("\u202f", " ")


def day_n(back: int) -> date:
    return TODAY - timedelta(days=back)


def profile(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            sa.insert(schema.app_setting),
            [
                {"user_id": USER, "key": "profile.height_mm", "value": "1800"},
                {"user_id": USER, "key": "profile.birth_date", "value": "1979-06-01"},
                {"user_id": USER, "key": "profile.sex", "value": "male"},
            ],
        )


def weigh(engine: Engine, kilos: str = "100", days: int = 30) -> None:
    for back in range(days):
        form = MeasurementForm(kilos, day_n(back).isoformat())
        body.create(engine, USER, "body.weight", form, TODAY.isoformat(), NOW)
    body.create(
        engine, USER, "body.body_fat", MeasurementForm("31", day_n(40).isoformat()), "2026-11-03", NOW
    )


def plan(engine: Engine, targets: dict[str, str] | None = None) -> None:
    form = PlanForm(None, day_n(30).isoformat(), None, targets or {"energy": "1700"})
    nutrition_plans.create(engine, USER, form, NOW)


def foods(engine: Engine) -> tuple[int, int]:
    """A plain food (100 kcal per 100 g) and a sweet one (same energy, 20 g sugars per 100 g)."""
    with engine.begin() as connection:
        ids = []
        for name, sugars in (("Plain", 0), ("Sweet", 20000)):
            ids.append(
                connection.execute(
                    sa.insert(schema.food).values(
                        user_id=USER, name=name, source="manual", created_at="2026-11-03T00:00:00Z",
                        energy=100, sugars=sugars,
                    )
                ).inserted_primary_key[0]
            )  # fmt: skip
    return ids[0], ids[1]


def eat(engine: Engine, food_id: int, back: int, kcal: int, *, complete: bool = True) -> None:
    day = day_n(back)
    item = EntryInput("lunch", food_id, grams=str(kcal), precision="weighed")
    food_log.add_entries(engine, USER, day, [item], NOW, TODAY)
    if complete:
        food_log.set_complete(engine, USER, day, True, NOW, TODAY)


def goal(client: TestClient, metric: str = "body.weight", **fields: object) -> None:
    body_ = {"metric_key": metric, **fields}
    if metric == "body.weight":
        body_.setdefault("comparator", "at_most")
        body_.setdefault("target", "85")
    assert client.post("/objectifs", json=body_, headers=HTMX).status_code == 204


def eaten_days(engine: Engine, count: int, kcal: int = 1600, *, first_back: int = 1) -> None:
    plain, _ = foods(engine)
    for back in range(first_back, first_back + count):
        eat(engine, plain, back, kcal)


# --- « 85 kg »


def test_weight_goal_with_few_complete_days_shows_a_plan_range_flagged_unreliable(
    client: TestClient, migrated_engine: Engine
) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    plan(migrated_engine)
    eaten_days(migrated_engine, 3)
    goal(client)
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert "100 kg (tendance)" in page and "reste 15 kg" in page
    # plan base 1700, expenditure 2232: -532 kcal/day, 115 500 kcal -> 174 to 290 days from 2026-11-03
    assert "entre le 26 avril et le 20 août 2027" in page
    assert TEXT("forecast.unreliable") in page
    assert "3 jours complets sur 14" in page
    detail = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert "Reste 15 kg \u00d7 7 700 kcal/kg = 115" in detail and "\u2212532 kcal/j" in detail
    assert TEXT("forecast.unreliable") in detail and "3 jours complets sur 14, minimum 7" in detail
    assert "bilan moyen" not in detail


@pytest.mark.parametrize(("count", "reliable"), [(6, False), (7, True), (9, True)])
def test_the_minimum_is_seven_complete_days_then_the_average_balance_drives_the_range(
    client: TestClient, migrated_engine: Engine, count: int, reliable: bool
) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    plan(migrated_engine)
    eaten_days(migrated_engine, count)
    goal(client)
    page = flat(client.get("/objectifs", headers=PAGE).text)
    detail = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert f"{count} jours complets sur 14" in page
    if reliable:  # mean balance 1600 - 2232 = -632 -> 147 to 244 days
        assert "entre le 30 mars et le 5 juillet 2027" in page
        assert TEXT("forecast.unreliable") not in page and TEXT("forecast.unreliable") not in detail
        assert f"bilan moyen \u2212632 kcal/j sur {count} jours complets" in detail
    else:
        assert "entre le 26 avril et le 20 août 2027" in page
        assert TEXT("forecast.unreliable") in page and "\u2212532 kcal/j" in detail


def test_reliability_counts_only_the_last_fourteen_days_and_today_once_complete(
    client: TestClient, migrated_engine: Engine
) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    plan(migrated_engine)
    plain, _ = foods(migrated_engine)
    for back in (13, 12):  # the oldest two days of the window
        eat(migrated_engine, plain, back, 1600)
    for back in (14, 15, 20):  # outside the window
        eat(migrated_engine, plain, back, 1600)
    goal(client)
    assert "2 jours complets sur 14" in flat(client.get("/objectifs", headers=PAGE).text)
    eat(migrated_engine, plain, 0, 1000, complete=False)  # today logged but not marked complete
    assert "2 jours complets sur 14" in flat(client.get("/objectifs", headers=PAGE).text)
    food_log.set_complete(migrated_engine, USER, TODAY, True, NOW, TODAY)
    assert "3 jours complets sur 14" in flat(client.get("/objectifs", headers=PAGE).text)


def test_an_incomplete_day_never_feeds_the_average(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    plan(migrated_engine)
    eaten_days(migrated_engine, 7)
    plain = 1  # the plain food `eaten_days` created
    eat(migrated_engine, plain, 8, 200, complete=False)  # a day with 200 kcal logged, not complete
    goal(client)
    detail = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert "bilan moyen \u2212632 kcal/j sur 7 jours complets" in detail


def test_without_a_plan_and_with_too_few_days_the_eta_has_no_rate(
    client: TestClient, migrated_engine: Engine
) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    eaten_days(migrated_engine, 3)
    goal(client)
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert TEXT("forecast.state.no_rate") in page and "entre le" not in page
    detail = client.get("/objectifs/1", headers=PAGE).text
    assert 'href="/nutrition"' in detail and 'href="/plans"' in detail


def test_without_a_plan_seven_complete_days_are_enough(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    eaten_days(migrated_engine, 7)
    goal(client)
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert "entre le 30 mars et le 5 juillet 2027" in page and TEXT("forecast.unreliable") not in page


def test_a_surplus_goes_the_wrong_way_and_a_met_target_is_reached(
    client: TestClient, migrated_engine: Engine
) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    eaten_days(migrated_engine, 7, kcal=3000)
    goal(client)
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert TEXT("forecast.state.wrong_way") in page
    goal(client, target="100")  # target equal to the trend: met, never auto-reached
    both = flat(client.get("/objectifs", headers=PAGE).text)
    assert TEXT("goal.progress.target_met") in both and TEXT("forecast.state.reached") in both
    detail = flat(client.get("/objectifs/2", headers=PAGE).text)
    assert TEXT("goal.progress.target_met_hint") in detail
    assert "En cours" in detail  # the status stays the user's


def test_one_reading_is_the_raw_value_and_no_reading_is_an_empty_state(
    client: TestClient, migrated_engine: Engine
) -> None:
    goal(client)
    assert TEXT("goal.progress.no_value") in flat(client.get("/objectifs", headers=PAGE).text)
    weigh(migrated_engine, days=1)
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert "100 kg (dernier relevé)" in page and "(tendance)" not in page


def test_a_weight_goal_deadline_needs_a_balance(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    plan(migrated_engine)
    goal(client, deadline="2027-01-31")  # 89 days: 115 500 / 89 = 1 298 kcal/day deficit
    detail = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert "Pour tenir le 31/01/2027" in detail and "\u22121 298 kcal/j" in detail


# --- « 10 km en 1 h »


def _run(engine: Engine, exercise_id: int, when: datetime, duration: str, kilometres: str) -> int:
    session_id = sessions.start(engine, USER, None, "gym", when, UTC)
    row = sessions.pick(engine, USER, session_id, None, exercise_id).block
    assert row is not None
    values = {"duration": duration, "distance": kilometres}
    sessions.confirm_set(engine, USER, session_id, row.id, "work", values, when)
    sessions.close(engine, USER, session_id, when + timedelta(hours=1))
    return session_id


def test_the_pace_goal_reads_the_best_qualifying_set_and_a_5_km_run_does_not_count(
    client: TestClient, migrated_engine: Engine
) -> None:
    ids = build_catalog(migrated_engine, with_templates=False)
    run = ids["course_exterieure"]
    goal(
        client, "performance.best_pace", target="6:00", exercise_id=str(ids["course_exterieure"]),
        min_distance="10", name="10 km en 1 h",
    )  # fmt: skip
    _run(migrated_engine, run, datetime(2026, 10, 20, 9, 0, tzinfo=UTC), "25:00", "5")  # 5:00 /km
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert "10 km en 1 h" in page and TEXT("goal.progress.no_qualifying_set", distance="10 km") in page
    assert "5:00" not in page.split("10 km en 1 h")[1].split("Nutrition")[0].replace("sur ≥", "")
    ten = _run(migrated_engine, run, datetime(2026, 10, 25, 9, 0, tzinfo=UTC), "1:01:40", "10")  # 6:10 /km
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert "6:10 /km" in page and "reste 0:10 /km" in page
    detail = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert "25/10/2026" in detail and "10 km" in detail and "1:01:40" in detail
    assert "20/10/2026" not in detail
    client.request("DELETE", f"/seances/{ten}", json={}, headers=HTMX)
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert TEXT("goal.progress.no_qualifying_set", distance="10 km") in page and "6:10" not in page


def test_a_faster_short_set_and_a_slower_long_one_pick_the_long_one(
    client: TestClient, migrated_engine: Engine
) -> None:
    ids = build_catalog(migrated_engine, with_templates=False)
    run = ids["course_exterieure"]
    goal(client, "performance.best_pace", target="6:00", exercise_id=str(run), min_distance="10")
    _run(migrated_engine, run, datetime(2026, 10, 20, 9, 0, tzinfo=UTC), "50:00", "10")  # 5:00? no: 5:00
    _run(migrated_engine, run, datetime(2026, 10, 21, 9, 0, tzinfo=UTC), "20:00", "5")  # 4:00 ignored
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert "5:00 /km" in page and "4:00" not in page and TEXT("goal.progress.target_met") in page


# --- « développé couché 100 kg »


def _bench(engine: Engine, bench: int) -> None:
    session_id = sessions.start(engine, USER, None, "gym", datetime(2026, 11, 2, 16, 0, tzinfo=UTC), UTC)
    row = sessions.pick(engine, USER, session_id, None, bench).block
    assert row is not None
    when = datetime(2026, 11, 2, 17, 0, tzinfo=UTC)
    sessions.confirm_set(engine, USER, session_id, row.id, "work", {"reps": "5", "weight": "85"}, when)
    sessions.close(engine, USER, session_id, when + timedelta(hours=1))


def test_the_1rm_goal_shows_measured_beside_the_flagged_estimate_and_the_formula(
    client: TestClient, migrated_engine: Engine
) -> None:
    ids = build_catalog(migrated_engine, with_templates=False)
    bench = ids["developpe_couche_barre"]
    goal(client, "performance.e1rm", target="100", exercise_id=str(bench))
    saved = client.post(f"/rm/{bench}", json={"n": "1", "weight": "95", "date": "2026-10-20"}, headers=HTMX)
    assert saved.status_code in (200, 204)
    _bench(migrated_engine, bench)  # 5 x 85 kg on 2026-11-02, Epley 99.2 kg
    row = flat(client.get("/objectifs", headers=PAGE).text)
    assert "95 kg mesuré le 20/10/2026" in row and "reste 5 kg" in row
    detail = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert "95 kg mesuré le 20/10/2026" in detail
    assert "99,2 kg" in detail and "Epley" in detail and "5 \u00d7 85 kg" in detail
    assert TEXT("goal.basis.estimate_flagged") in detail
    assert 'href="/progression/' in client.get("/objectifs/1", headers=PAGE).text
    changed = client.patch("/reglages", json={"rm_formula": "brzycki"}, headers=HTMX)
    assert changed.status_code == 200
    after = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert "95 kg mesuré le 20/10/2026" in after and "Epley" not in after.split("Comment")[0]
    assert "Brzycki" in after and "99,2 kg" not in after


def test_the_1rm_goal_without_a_measure_reads_the_estimate(
    client: TestClient, migrated_engine: Engine
) -> None:
    ids = build_catalog(migrated_engine, with_templates=False)
    goal(client, "performance.e1rm", target="100", exercise_id=str(ids["developpe_couche_barre"]))
    assert TEXT("goal.progress.no_value") in flat(client.get("/objectifs", headers=PAGE).text)
    _bench(migrated_engine, ids["developpe_couche_barre"])
    detail = flat(client.get("/objectifs/1", headers=PAGE).text)
    assert "99,2 kg estimé (Epley)" in detail and TEXT("goal.basis.estimate_flagged") not in detail


# --- nutrition adherence


def test_the_plan_row_shows_the_days_on_target_over_the_complete_days(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(migrated_engine, {"energy": "2200", "sugars": "50"})
    plain, sweet = foods(migrated_engine)
    # five complete days: 2200 plain (ok), 2200 plain (ok), 2500 plain (energy off), two days with
    # 300 g of sweet foods = 60 g sugars (over the cap), 2200 kcal
    for back in (1, 2):
        eat(migrated_engine, plain, back, 2200)
    eat(migrated_engine, plain, 3, 2500)
    for back in (4, 5):
        eat(migrated_engine, sweet, back, 2200)  # 2200 g * 20 g/100 g = 440 g sugars: over the cap
    for back in (6, 7):  # incomplete days are not judged
        eat(migrated_engine, plain, back, 100, complete=False)
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert "Énergie : 4 jours sur 5" in page
    assert "Sucres : 3 jours sur 5" in page


def test_without_a_complete_day_the_plan_row_says_nothing_to_judge(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(migrated_engine)
    assert TEXT("adherence.none") in flat(client.get("/objectifs", headers=PAGE).text)


def test_a_training_day_target_includes_its_exercise(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    plan(migrated_engine, {"energy": "2200"})
    plain, _ = foods(migrated_engine)
    ids = build_catalog(migrated_engine, with_templates=False)
    when = datetime.combine(day_n(1), datetime.min.time(), tzinfo=UTC) + timedelta(hours=10)
    _run(migrated_engine, ids["course_exterieure"], when, "1:00:00", "10")
    # 2200 kcal on a day whose target is 2200 + the run: within 10 % only on the rest day
    eat(migrated_engine, plain, 1, 2200)
    eat(migrated_engine, plain, 2, 2200)
    page = flat(client.get("/objectifs", headers=PAGE).text)
    assert "Énergie : 1 jour sur 2" in page


# --- home summary


def test_the_home_summary_answers_the_three_questions_below_the_start_block(
    client: TestClient, migrated_engine: Engine
) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    plan(migrated_engine)
    plain, _ = foods(migrated_engine)
    eat(migrated_engine, plain, 0, 1450, complete=False)
    ids = build_catalog(migrated_engine, with_templates=False)
    goal(client)
    goal(client, "performance.e1rm", target="100", exercise_id=str(ids["developpe_couche_barre"]))
    html = client.get("/", headers=PAGE).text
    text = flat(html)
    assert text.index("Nouvelle séance") < text.index("Mes objectifs")
    assert "100 kg" in text and "reste 15 kg" in text
    assert TEXT("goal.progress.no_value") in text  # the 1RM goal has no set yet
    assert "Mangé 1450 kcal" in text.replace(" kcal", " kcal").replace("1 450", "1450")
    assert "Dépensé 2232 kcal" in text.replace("2 232", "2232") and "Cible 1700 kcal" in text.replace(
        "1 700", "1700"
    )
    assert "Reste 250 kcal" in text
    assert text.index("Aujourd\u2019hui") < text.index("À ce rythme")
    assert "entre le 26 avril et le 20 août 2027" in text and TEXT("forecast.unreliable") in text
    assert "0 jour complet sur 14" in text


def test_the_empty_home_summary_links_to_the_empty_states(client: TestClient) -> None:
    html = client.get("/", headers=PAGE).text
    text = flat(html)
    assert TEXT("home.summary.no_goal") in text and TEXT("home.summary.no_weight_goal") in text
    assert TEXT("home.summary.no_plan") in text
    for href in ("/objectifs/nouveau", "/plans/nouveau"):
        assert f'href="{href}"' in html


def test_resuming_an_open_session_keeps_the_resume_block_first(
    client: TestClient, migrated_engine: Engine
) -> None:
    ids = build_catalog(migrated_engine, with_templates=False)
    sessions.start(migrated_engine, USER, None, "gym", NOW, UTC)
    assert ids
    html = client.get("/", headers=PAGE).text
    assert html.index("resume") < html.index("Mes objectifs")


# --- nothing stored


def test_overview_and_summary_write_nothing(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    plan(migrated_engine)
    eaten_days(migrated_engine, 8)
    goal(client)
    statements: list[str] = []

    @event.listens_for(migrated_engine, "before_cursor_execute")
    def _record(
        connection: object, cursor: object, statement: str, parameters: object, context: object, many: bool
    ) -> None:
        statements.append(statement.lstrip().split(None, 1)[0].upper())

    goal_progress.goals_overview(migrated_engine, USER, TODAY)
    overview = len(statements)
    goal_progress.home_summary(migrated_engine, USER, TODAY)
    goal_progress.goal_progress(migrated_engine, USER, 1, TODAY)
    event.remove(migrated_engine, "before_cursor_execute", _record)
    assert not {"INSERT", "UPDATE", "DELETE"} & set(statements)
    assert overview < 30
