"""Nutrition plan operations on a real database (N4, D-150, D-152)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import nutrition_plans as rules
from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.domain.foods import Amounts
from upkeep.services import nutrition_days
from upkeep.services import nutrition_plans as plans
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import db, schema

USER = 1
OTHER = 2
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def form(start: date, end: date | None = None, energy: str = "2200", **targets: str) -> PlanForm:
    return PlanForm(None, start.isoformat(), end.isoformat() if end else None, {"energy": energy, **targets})


def codes(call: object) -> set[tuple[str, str]]:
    with pytest.raises(CatalogError) as caught:
        call()  # type: ignore[operator]
    return {(p.field, p.code) for p in caught.value.problems}


def rows(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.nutrition_plan).order_by(schema.nutrition_plan.c.id)))


def test_create_converts_units_and_get_reads_it_back(migrated_engine: Engine) -> None:
    plan_id = plans.create(migrated_engine, USER, form(day(0), sugars="50", fibre="30,5"), NOW)
    view = plans.get(migrated_engine, USER, plan_id)
    assert (view.start, view.end, view.targets.of("energy")) == (day(0), None, 2200)
    assert (view.targets.of("sugars"), view.targets.of("fibre")) == (50_000, 30_500)
    assert rows(migrated_engine)[0].created_at.startswith("2026-11-03T18:04:05")


def test_an_open_ended_plan_is_closed_by_its_successor_in_the_same_transaction(
    migrated_engine: Engine,
) -> None:
    first = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    second = plans.create(migrated_engine, USER, form(day(-10), energy="2000"), NOW)
    assert plans.get(migrated_engine, USER, first).end == day(-11)
    assert plans.get(migrated_engine, USER, second).end is None


def test_a_refused_creation_writes_nothing_and_does_not_close_the_open_plan(migrated_engine: Engine) -> None:
    plans.create(migrated_engine, USER, form(day(-30), day(-20)), NOW)
    open_plan = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    before = rows(migrated_engine)
    # overlaps the closed plan AND would succeed the open one: refused whole
    assert ("start", "plan_overlap") in codes(
        lambda: plans.create(migrated_engine, USER, form(day(-25)), NOW)
    )
    assert rows(migrated_engine) == before
    assert plans.get(migrated_engine, USER, open_plan).end is None


@pytest.mark.parametrize(
    ("start", "end"),
    [(-25, None), (-30, -30), (-20, -15), (-10, -5), (-40, -20), (-31, 5)],
    ids=[
        "inside-closed",
        "same-start",
        "inside-closed-2",
        "same-start-as-open",
        "overlaps-both",
        "spans-all",
    ],
)
def test_overlapping_plans_are_refused(migrated_engine: Engine, start: int, end: int | None) -> None:
    plans.create(migrated_engine, USER, form(day(-30), day(-20)), NOW)
    plans.create(migrated_engine, USER, form(day(-10)), NOW)
    found = codes(
        lambda: plans.create(migrated_engine, USER, form(day(start), day(end) if end else None), NOW)
    )
    assert ("start", "plan_overlap") in found
    assert len(rows(migrated_engine)) == 2


def test_adjacent_and_dated_plans_are_allowed(migrated_engine: Engine) -> None:
    plans.create(migrated_engine, USER, form(day(-30), day(-21)), NOW)
    plans.create(migrated_engine, USER, form(day(-20), day(-11)), NOW)  # adjacent: end D, start D+1
    plans.create(migrated_engine, USER, form(day(5), day(9)), NOW)  # a gap and the future
    assert len(rows(migrated_engine)) == 3


def test_an_earlier_open_ended_plan_overlapping_a_later_one_is_refused(migrated_engine: Engine) -> None:
    plans.create(migrated_engine, USER, form(day(0)), NOW)  # open from today
    assert ("start", "plan_overlap") in codes(
        lambda: plans.create(migrated_engine, USER, form(day(-10)), NOW)  # open too, starts before
    )


def test_invalid_input_reports_every_problem_and_writes_nothing(migrated_engine: Engine) -> None:
    found = codes(
        lambda: plans.create(
            migrated_engine, USER, PlanForm(None, "nope", None, {"energy": "", "protein": "5000"}), NOW
        )
    )
    assert {("start", "bad_date"), ("energy", "required")} <= found
    assert rows(migrated_engine) == []


def test_update_rewrites_the_plan_and_refuses_overlap_without_closing(migrated_engine: Engine) -> None:
    a = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    b = plans.create(migrated_engine, USER, form(day(-10)), NOW)  # a ends day(-11)
    assert plans.update(migrated_engine, USER, b, form(day(-8), energy="2400")).targets.of("energy") == 2400
    assert plans.get(migrated_engine, USER, a).end == day(-11)  # not reopened
    assert ("start", "plan_overlap") in codes(lambda: plans.update(migrated_engine, USER, b, form(day(-15))))
    assert plans.get(migrated_engine, USER, b).start == day(-8)  # untouched by the refusal
    # a plan never overlaps itself: re-saving its own period is fine
    assert plans.update(migrated_engine, USER, a, form(day(-30), day(-11))).end == day(-11)


def test_a_past_day_is_judged_against_the_plan_active_that_day(migrated_engine: Engine) -> None:
    plans.create(migrated_engine, USER, form(day(-30), energy="2000"), NOW)
    plans.create(migrated_engine, USER, form(day(-10), energy="2600"), NOW)
    eaten = Amounts({"energy": 2300}, frozenset())
    old = rules.judge(plans.active_on(migrated_engine, USER, day(-20)).targets, eaten)  # type: ignore[union-attr]
    new = rules.judge(plans.active_on(migrated_engine, USER, day(-5)).targets, eaten)  # type: ignore[union-attr]
    assert (old[0].target, old[0].state) == (2000, "exceeded")
    assert (new[0].target, new[0].state) == (2600, "remaining")
    none = nutrition_days.nutrition_day(migrated_engine, USER, day(-40))
    assert none.plan is None and none.judgements == ()
    assert nutrition_days.nutrition_day(migrated_engine, USER, day(-5)).judgements[0].key == "energy"


def test_active_on_at_the_bounds(migrated_engine: Engine) -> None:
    plan_id = plans.create(migrated_engine, USER, form(day(-5), day(-1)), NOW)
    assert plans.active_on(migrated_engine, USER, day(-6)) is None
    assert plans.active_on(migrated_engine, USER, day(-5)).id == plan_id  # type: ignore[union-attr]
    assert plans.active_on(migrated_engine, USER, day(-1)).id == plan_id  # type: ignore[union-attr]
    assert plans.active_on(migrated_engine, USER, day(0)) is None


def test_plans_between_returns_every_plan_sharing_a_day_and_plan_on_picks_per_day(
    migrated_engine: Engine,
) -> None:
    a = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    b = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    with db.read_transaction(migrated_engine) as connection:
        found = plans.plans_between(connection, USER, day(-20), day(0))
        assert {p.id for p in found} == {a, b}
        assert {p.id for p in plans.plans_between(connection, USER, day(-3), day(0))} == {b}
        assert plans.plans_between(connection, USER, day(-60), day(-40)) == []
    assert rules.plan_on(found, day(-20)).id == a  # type: ignore[union-attr]
    assert rules.plan_on(found, day(-5)).id == b  # type: ignore[union-attr]


def test_soft_delete_keeps_the_row_frees_the_period_and_ends_judging(migrated_engine: Engine) -> None:
    a = plans.create(migrated_engine, USER, form(day(-30), day(-11)), NOW)
    b = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    plans.delete(migrated_engine, USER, b, NOW)
    stored = rows(migrated_engine)
    assert len(stored) == 2 and stored[1].deleted_at is not None
    assert plans.active_on(migrated_engine, USER, day(-5)) is None
    assert plans.plans_page(migrated_engine, USER, TODAY).current == ()
    plans.create(migrated_engine, USER, form(day(-10), energy="1800"), NOW)  # the period is free again
    with pytest.raises(NotFoundError):
        plans.get(migrated_engine, USER, b)
    with pytest.raises(NotFoundError):
        plans.delete(migrated_engine, USER, b, NOW)
    assert plans.get(migrated_engine, USER, a).end == day(-11)


def test_unknown_and_foreign_plans_are_not_found(migrated_engine: Engine) -> None:
    plan_id = plans.create(migrated_engine, USER, form(day(0)), NOW)
    for call in (
        lambda: plans.get(migrated_engine, OTHER, plan_id),
        lambda: plans.get(migrated_engine, USER, 999),
        lambda: plans.update(migrated_engine, OTHER, plan_id, form(day(0))),
        lambda: plans.update(migrated_engine, USER, 999, form(day(0))),
        lambda: plans.delete(migrated_engine, OTHER, plan_id, NOW),
    ):
        with pytest.raises(NotFoundError):
            call()
    assert plans.active_on(migrated_engine, OTHER, day(0)) is None
    assert rows(migrated_engine)[0].deleted_at is None


def test_other_users_plans_do_not_overlap_mine(migrated_engine: Engine) -> None:
    plans.create(migrated_engine, OTHER, form(day(0)), NOW)
    plans.create(migrated_engine, USER, form(day(0)), NOW)
    assert len(rows(migrated_engine)) == 2


def test_plans_page_splits_current_upcoming_and_past(migrated_engine: Engine) -> None:
    assert plans.plans_page(migrated_engine, USER, TODAY).is_empty
    past = plans.create(migrated_engine, USER, form(day(-30), day(-11)), NOW)
    current = plans.create(migrated_engine, USER, form(day(-10), day(10)), NOW)
    later = plans.create(migrated_engine, USER, form(day(30), day(40)), NOW)
    soon = plans.create(migrated_engine, USER, form(day(11), day(20)), NOW)
    page = plans.plans_page(migrated_engine, USER, TODAY)
    assert [p.id for p in page.current] == [current]
    assert [p.id for p in page.upcoming] == [soon, later]
    assert [p.id for p in page.past] == [past]
    on_the_last_day = plans.plans_page(migrated_engine, USER, day(10))
    assert [p.id for p in on_the_last_day.current] == [current]


def test_new_form_prefills_targets_and_announces_the_closing(migrated_engine: Engine) -> None:
    empty = plans.new_form(migrated_engine, USER, TODAY)
    assert empty.closes is None and empty.targets.of("energy") is None and empty.start == TODAY
    plans.create(migrated_engine, USER, form(day(-30), day(-21), energy="1900"), NOW)
    latest = plans.new_form(migrated_engine, USER, TODAY)
    assert latest.targets.of("energy") == 1900 and latest.closes is None  # latest plan, nothing to close
    open_plan = plans.create(migrated_engine, USER, form(day(-10), energy="2100", sugars="40"), NOW)
    view = plans.new_form(migrated_engine, USER, TODAY)
    assert view.closes is not None and view.closes.id == open_plan
    assert view.closes_end == day(-1) and view.targets.of("sugars") == 40_000
    assert plans.new_form(migrated_engine, USER, day(-10)).closes is None  # equal starts: refused, not closed


def test_a_start_inside_an_open_plan_is_a_successor_even_with_an_end(migrated_engine: Engine) -> None:
    first = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    plans.create(migrated_engine, USER, form(day(-5), day(-3)), NOW)
    assert plans.get(migrated_engine, USER, first).end == day(-6)
