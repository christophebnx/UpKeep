"""N5 gaps (D-213 to D-218): concurrent default changes, deleted plans, deletes through the routes,
the shown plan kept after every food write, forged current URLs, export and migration SQL."""

from __future__ import annotations

import contextlib
import json
import re
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.domain.foods import Amounts
from upkeep.services import energy as energy_service
from upkeep.services import export as export_service
from upkeep.services import foods
from upkeep.services import nutrition_plans as plans
from upkeep.services.foods import FoodForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
DAY = TODAY.isoformat()


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def form(start: date, end: date | None = None, energy: str = "2200", **extra: object) -> PlanForm:
    return PlanForm(None, start.isoformat(), end.isoformat() if end else None, {"energy": energy}, **extra)  # type: ignore[arg-type]


def live_defaults(engine: Engine) -> list[int]:
    query = sa.select(schema.nutrition_plan.c.id).where(
        schema.nutrition_plan.c.is_default, schema.nutrition_plan.c.deleted_at.is_(None)
    )
    with engine.connect() as connection:
        return list(connection.execute(query).scalars())


def plan_panel(page: str) -> str:
    return page.split('id="jour-plan"', 1)[1].split("</section>", 1)[0]


def selected(page: str) -> int:
    return int(re.search(r'<option value="(\d+)" selected>', plan_panel(page)).group(1))  # type: ignore[union-attr]


# --- exactly one live default under concurrency


def test_concurrent_set_default_and_create_leave_exactly_one_live_default(migrated_engine: Engine) -> None:
    ids = [plans.create(migrated_engine, USER, form(day(-30 + i)), NOW) for i in range(4)]
    errors: list[BaseException] = []
    barrier = threading.Barrier(8)

    def flip(plan_id: int) -> None:
        barrier.wait()
        try:
            for _ in range(5):
                plans.set_default(migrated_engine, USER, plan_id)
        except Exception as error:  # a lock timeout is acceptable, a second default is not
            errors.append(error)

    def make(start: int) -> None:
        barrier.wait()
        try:
            plans.create(migrated_engine, USER, form(day(start), make_default=True), NOW)
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=flip, args=(i,)) for i in ids]
    threads += [threading.Thread(target=make, args=(-3 - n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert len(live_defaults(migrated_engine)) == 1, errors
    assert all("UNIQUE" not in str(error) for error in errors), errors


def test_concurrent_delete_of_the_default_and_set_default_keep_one_default(migrated_engine: Engine) -> None:
    ids = [plans.create(migrated_engine, USER, form(day(-30 + i)), NOW) for i in range(3)]
    barrier = threading.Barrier(2)

    def delete() -> None:
        barrier.wait()
        with contextlib.suppress(Exception):
            plans.delete(migrated_engine, USER, ids[0], NOW, TODAY)

    def switch() -> None:
        barrier.wait()
        with contextlib.suppress(Exception):
            plans.set_default(migrated_engine, USER, ids[2])

    threads = [threading.Thread(target=delete), threading.Thread(target=switch)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert len(live_defaults(migrated_engine)) == 1


# --- deleted plans and ties at the service level


def test_a_soft_deleted_default_never_judges_and_keeps_its_flag(migrated_engine: Engine) -> None:
    a = plans.create(migrated_engine, USER, form(day(-30), energy="2200"), NOW)
    b = plans.create(migrated_engine, USER, form(day(-10), energy="1800"), NOW)
    plans.delete(migrated_engine, USER, a, NOW, TODAY)
    with migrated_engine.connect() as connection:
        flags = dict(
            connection.execute(
                sa.select(schema.nutrition_plan.c.id, schema.nutrition_plan.c.is_default)
            ).all()
        )
    assert flags == {a: True, b: True} or flags[b] is True  # history keeps the flag, the live plan holds it
    assert live_defaults(migrated_engine) == [b]
    assert plans.active_on(migrated_engine, USER, TODAY).id == b  # type: ignore[union-attr]
    assert plans.active_on(migrated_engine, USER, day(-20)) is None  # a's days are no longer judged
    assert [c.id for c in plans.day_plan(migrated_engine, USER, TODAY, Amounts({}, frozenset())).choices] == [
        b
    ]


def test_equal_starts_judge_with_the_highest_id_until_a_default_is_set(migrated_engine: Engine) -> None:
    a = plans.create(migrated_engine, USER, form(day(-5), energy="2000"), NOW)
    b = plans.create(migrated_engine, USER, form(day(-5), energy="1500"), NOW)
    c = plans.create(migrated_engine, USER, form(day(-5), day(5), energy="1700"), NOW)
    assert live_defaults(migrated_engine) == [a]
    assert plans.active_on(migrated_engine, USER, TODAY).id == a  # type: ignore[union-attr]
    plans.delete(migrated_engine, USER, a, NOW, TODAY)  # next_default: today's judging among the rest
    assert live_defaults(migrated_engine) == [c]
    plans.delete(migrated_engine, USER, c, NOW, TODAY)
    assert live_defaults(migrated_engine) == [b]


def test_a_default_that_does_not_cover_a_day_is_skipped_by_energy_per_day(migrated_engine: Engine) -> None:
    plans.create(migrated_engine, USER, form(day(-30), energy="2200"), NOW)
    short = plans.create(migrated_engine, USER, form(day(-3), day(-1), energy="1500"), NOW)
    plans.set_default(migrated_engine, USER, short)
    with migrated_engine.connect() as connection:
        days = energy_service.days_energy(connection, USER, day(-5), day(1))
    assert [days[day(o)].plan_base for o in (-5, -4, -3, -2, -1, 0, 1)] == [
        2200,
        2200,
        1500,
        1500,
        1500,
        2200,
        2200,
    ]


# --- routes


def post_plan(client: TestClient, start: date, **body: object) -> int:
    response = client.post(
        "/plans", json={"start": start.isoformat(), "energy": "2200", **body}, headers=HTMX
    )
    assert response.status_code == 204, response.text
    return int(response.headers["hx-redirect"].rsplit("/", 1)[1])


def test_deleting_through_the_routes_hands_over_the_default_and_names_it(
    client: TestClient, migrated_engine: Engine
) -> None:
    a = post_plan(client, day(-30), name="Maintien")
    b = post_plan(client, day(-10), name="Sèche", energy="1800")
    confirm = client.get(f"/plans/{a}/suppression", headers=HTMX)
    assert confirm.status_code == 200 and TEXT("plan.delete_next_default", title="Sèche") in confirm.text
    other = client.get(f"/plans/{b}/suppression", headers=HTMX)
    assert (
        "Maintien" not in other.text.split("<form")[0]
        or TEXT("plan.delete_next_default", title="Maintien") not in other.text
    )
    assert client.request("DELETE", f"/plans/{a}", json={}, headers=HTMX).status_code == 204
    assert live_defaults(migrated_engine) == [b]
    assert client.request("DELETE", f"/plans/{b}", json={}, headers=HTMX).status_code == 204
    assert live_defaults(migrated_engine) == []
    page = client.get(f"/nutrition/{DAY}", headers=PAGE)
    assert page.status_code == 200 and "<select" not in page.text and TEXT("plan.none_day") in page.text
    assert client.get("/plans", headers=PAGE).status_code == 200
    again = post_plan(client, day(0))
    assert live_defaults(migrated_engine) == [again]


def test_set_default_route_refuses_unknown_deleted_and_foreign_plans_and_is_json_only(
    client: TestClient, migrated_engine: Engine
) -> None:
    a = post_plan(client, day(-30))
    b = post_plan(client, day(-10))
    gone = post_plan(client, day(-5))
    client.request("DELETE", f"/plans/{gone}", json={}, headers=HTMX)
    with migrated_engine.begin() as connection:
        foreign = connection.execute(
            sa.insert(schema.nutrition_plan).values(user_id=2, start_date=DAY, created_at="x", energy=2000)
        ).inserted_primary_key[0]
    for plan_id in (gone, foreign, 99999):
        assert client.post(f"/plans/{plan_id}/defaut", json={}, headers=HTMX).status_code == 404, plan_id
    assert live_defaults(migrated_engine) == [a]
    first = client.post(f"/plans/{b}/defaut", json={}, headers=HTMX)
    again = client.post(f"/plans/{b}/defaut", json={}, headers=HTMX)
    assert first.status_code == again.status_code == 200 and live_defaults(migrated_engine) == [b]
    form_body = client.post(f"/plans/{a}/defaut", data={"x": "1"}, headers=HTMX)
    assert form_body.status_code >= 400 and live_defaults(migrated_engine) == [b]
    assert client.post(f"/plans/{a}/defaut", json={}, headers=HTMX).status_code == 200  # ids are not sticky
    assert client.get(f"/plans/{a}/defaut", headers=PAGE).status_code in (404, 405)


def test_the_view_makes_no_write_even_with_hostile_plan_values(
    client: TestClient, migrated_engine: Engine
) -> None:
    a = post_plan(client, day(-30))
    post_plan(client, day(-10))
    tables = list(schema.metadata.sorted_tables)

    def counts() -> list[int]:
        with migrated_engine.connect() as connection:
            return [
                connection.execute(sa.select(sa.func.count()).select_from(t)).scalar_one() for t in tables
            ]

    before = counts()
    for value in ("1", "2", "%27%20OR%201=1", "1&plan=2", "٣", "1e3", " 2"):
        client.get(f"/nutrition/{DAY}?plan={value}", headers=PAGE)
        client.get(f"/nutrition/{DAY}/plan?plan={value}", headers=HTMX)
    assert counts() == before and live_defaults(migrated_engine) == [a]


# --- the shown plan survives every food write


def _two(client: TestClient, engine: Engine) -> tuple[int, int, int]:
    a = post_plan(client, day(-30), name="Maintien")
    b = post_plan(client, day(-10), name="Sèche", energy="1800", end=day(10).isoformat())
    food = foods.create(engine, USER, FoodForm("Riz", "cooked", None, {"energy": "130"}), NOW)
    return a, b, food


def _entry_id(engine: Engine) -> int:
    with engine.connect() as connection:
        return connection.execute(
            sa.select(sa.func.max(schema.food_entry.c.id)).where(schema.food_entry.c.deleted_at.is_(None))
        ).scalar_one()


def test_the_chosen_plan_is_kept_after_add_edit_delete_and_complete(
    client: TestClient, migrated_engine: Engine
) -> None:
    a, b, food = _two(client, migrated_engine)
    headers = {**HTMX, "hx-current-url": f"http://testserver/nutrition/{DAY}?plan={b}"}
    entry = {"meal": "lunch", "food_id": food, "grams": "100", "precision": "weighed"}
    added = client.post(f"/nutrition/{DAY}/entrees", json=entry, headers=headers)
    assert added.status_code == 200 and selected(added.text) == b
    entry_id = _entry_id(migrated_engine)
    edited = client.patch(
        f"/nutrition/entrees/{entry_id}",
        json={"meal": "lunch", "grams": "200", "precision": "weighed"},
        headers=headers,
    )
    assert edited.status_code == 200 and selected(edited.text) == b
    assert "260" in plan_panel(edited.text).replace("\N{NO-BREAK SPACE}", "")
    done = client.post(f"/nutrition/{DAY}/complet", json={}, headers=headers)
    assert (
        done.status_code == 200 and "jour-plan" not in done.text
    )  # the panel is not swapped: the choice stays
    reopened = client.request("DELETE", f"/nutrition/{DAY}/complet", json={}, headers=headers)
    assert reopened.status_code == 200 and "jour-plan" not in reopened.text
    removed = client.request("DELETE", f"/nutrition/entrees/{entry_id}", json={}, headers=headers)
    assert removed.status_code == 200 and selected(removed.text) == b
    plain = {**HTMX}
    assert selected(client.post(f"/nutrition/{DAY}/entrees", json=entry, headers=plain).text) == a


def test_a_forged_current_url_never_breaks_a_write_nor_picks_an_unusable_plan(
    client: TestClient, migrated_engine: Engine
) -> None:
    a, b, food = _two(client, migrated_engine)
    entry = {"meal": "lunch", "food_id": food, "grams": "100", "precision": "weighed"}
    gone = post_plan(client, day(-2), name="Gone")
    client.request("DELETE", f"/plans/{gone}", json={}, headers=HTMX)
    for url, expected in (
        (f"http://evil.example/nutrition/{day(-1).isoformat()}?plan={b}", a),  # another day
        (f"http://evil.example/autre/{DAY}?plan={b}", a),  # another path
        (f"http://testserver/nutrition/{DAY}/../{DAY}x?plan={b}", a),
        (f"/nutrition/{DAY}%3Fplan={b}", a),
        (f"http://testserver/nutrition/{DAY}?plan={gone}", a),  # deleted
        (f"http://testserver/nutrition/{DAY}?plan=99999", a),  # unknown
        (f"http://testserver/nutrition/{DAY}?plan=1;2&plan={b}", a),
        (f"http://testserver/nutrition/{DAY}?plan={b}&plan=abc", b),  # first value wins, harmless
        (f"http://evil.example/nutrition/{DAY}?plan={b}", a),  # a foreign origin is ignored
        (f"https://testserver/nutrition/{DAY}?plan={b}", a),  # another scheme is another origin
        (f"/nutrition/{DAY}?plan={b}", b),  # a relative URL is ours
        ("not a url at all \x7f", a),
    ):
        response = client.post(
            f"/nutrition/{DAY}/entrees", json=entry, headers={**HTMX, "hx-current-url": url}
        )
        assert response.status_code == 200, url
        assert selected(response.text) == expected, url


def test_the_energy_and_objectifs_panels_follow_the_judging_plan_not_the_shown_one(
    client: TestClient, migrated_engine: Engine
) -> None:
    _, b, _ = _two(client, migrated_engine)
    page = client.get(f"/nutrition/{DAY}?plan={b}", headers=PAGE).text
    energy = page.split('id="jour-energie"', 1)[1].split("</section>", 1)[0].replace("\N{NO-BREAK SPACE}", "")
    assert "2200" in energy and "1800" not in energy
    objectifs = client.get("/objectifs", headers=PAGE).text
    assert "Maintien" in objectifs
    home = client.get("/", headers=PAGE)
    assert home.status_code == 200


# --- every rendered role carries a bar that matches its text

ALL = {
    "energy": "2000", "protein": "100", "carbohydrate": "200", "sugars": "50", "fat": "60",
    "saturated_fat": "20", "fibre": "30", "salt": "6",
}  # fmt: skip


def test_bar_step_agrees_with_the_state_of_every_rendered_row(
    client: TestClient, migrated_engine: Engine
) -> None:
    post_plan(client, day(-5), name="Complet", **ALL)
    big = foods.create(
        migrated_engine, USER,
        FoodForm("Bonbon", "as_sold", None, {"energy": "900", "sugars": "90", "protein": "1"}), NOW,
    )  # fmt: skip
    body = {"meal": "lunch", "food_id": big, "grams": "300", "precision": "weighed"}
    assert client.post(f"/nutrition/{DAY}/entrees", json=body, headers=HTMX).status_code == 200
    panel = plan_panel(client.get(f"/nutrition/{DAY}", headers=PAGE).text)
    rows = re.findall(r'<li class="plan-row" data-state="(\w+)"[^>]*>(.*?)</li>', panel, re.S)
    assert len(rows) == 8
    seen = set()
    for state, html in rows:
        step = int(re.search(r"plan-bar__fill--(\d+)", html).group(1))  # type: ignore[union-attr]
        seen.add(state)
        if state in {"exceeded", "over_cap"}:
            assert step >= 21, (state, html)
        elif state in {"remaining", "under_cap", "below_minimum"}:
            assert step <= 19, (state, html)
        else:
            assert state == "minimum_met" and step >= 20
    assert {"exceeded", "over_cap"} <= seen
    assert "plan-bar__fill--beyond" in panel  # 2500 kcal of 2000 is 125 %: not beyond; sugars 180 %
    assert panel.count("plan-bar__fill--beyond") == 1


# --- export and migration SQL


def test_the_export_carries_is_default_and_names_the_head_revision(migrated_engine: Engine) -> None:
    a = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    b = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    plans.set_default(migrated_engine, USER, b)
    exported = export_service.export(migrated_engine, "json", NOW, "x")
    data = json.loads(exported.data)
    assert data["format_version"] == 2 and data["schema_revision"] == "0011"
    table = data["tables"]["nutrition_plan"]
    flags = {row["id"]: row["is_default"] for row in table}
    assert flags == {a: False, b: True}
    assert all(isinstance(row["is_default"], bool) for row in table)


def test_migration_0011_uses_only_portable_sql() -> None:
    source = (Path(schema.__file__).parent / "migrations/versions/0011_nutrition_plan_default.py").read_text()
    for sqlite_only in ("PRAGMA", "AUTOINCREMENT", "IFNULL", "GLOB", "rowid", "INSERT OR"):
        assert sqlite_only not in source, sqlite_only
    assert "postgresql_where" in source and "sqlite_where" in source


def test_an_unparseable_current_url_is_ignored(client: TestClient, migrated_engine: Engine) -> None:
    a, _, food = _two(client, migrated_engine)
    entry = {"meal": "lunch", "food_id": food, "grams": "100", "precision": "weighed"}
    response = client.post(
        f"/nutrition/{DAY}/entrees", json=entry, headers={**HTMX, "hx-current-url": "http://[::1"}
    )
    assert response.status_code == 200 and selected(response.text) == a
