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


def defaults(engine: Engine) -> list[int]:
    return [r.id for r in rows(engine) if r.is_default and r.deleted_at is None]


def test_the_first_plan_is_the_default_and_a_later_one_is_not(migrated_engine: Engine) -> None:
    first = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    second = plans.create(migrated_engine, USER, form(day(-10), energy="2000"), NOW)
    assert defaults(migrated_engine) == [first]
    assert plans.get(migrated_engine, USER, first).end is None  # no automatic close any more
    assert plans.get(migrated_engine, USER, second).is_default is False


def test_plans_may_overlap_in_any_way(migrated_engine: Engine) -> None:
    plans.create(migrated_engine, USER, form(day(-30), day(-20)), NOW)
    plans.create(migrated_engine, USER, form(day(-10)), NOW)
    for start, end in [(-25, None), (-30, -30), (-20, -15), (-10, -5), (-40, -20), (-31, 5)]:
        plans.create(migrated_engine, USER, form(day(start), day(end) if end else None), NOW)
    assert len(rows(migrated_engine)) == 8
    assert len(defaults(migrated_engine)) == 1


def test_close_previous_ends_the_judging_open_plan_the_day_before_and_passes_the_default(
    migrated_engine: Engine,
) -> None:
    first = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    plan = PlanForm(None, day(-10).isoformat(), None, {"energy": "2000"}, close_previous=True)
    second = plans.create(migrated_engine, USER, plan, NOW)
    assert plans.get(migrated_engine, USER, first).end == day(-11)
    assert defaults(migrated_engine) == [second]


def test_close_previous_keeps_the_default_when_the_closed_plan_was_not_it(migrated_engine: Engine) -> None:
    default = plans.create(migrated_engine, USER, form(day(-60), day(-50)), NOW)
    open_plan = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    plan = PlanForm(None, day(-10).isoformat(), None, {"energy": "2000"}, close_previous=True)
    plans.create(migrated_engine, USER, plan, NOW)
    assert plans.get(migrated_engine, USER, open_plan).end == day(-11)
    assert defaults(migrated_engine) == [default]


def test_close_previous_with_nothing_to_close_is_ignored(migrated_engine: Engine) -> None:
    closed = plans.create(migrated_engine, USER, form(day(-30), day(-20)), NOW)
    plan = PlanForm(None, day(-10).isoformat(), None, {"energy": "2000"}, close_previous=True)
    plans.create(migrated_engine, USER, plan, NOW)
    assert plans.get(migrated_engine, USER, closed).end == day(-20)
    same_start = PlanForm(None, day(-10).isoformat(), None, {"energy": "2000"}, close_previous=True)
    plans.create(migrated_engine, USER, same_start, NOW)  # starts the day the open plan starts
    assert len(rows(migrated_engine)) == 3


def test_make_default_moves_the_flag(migrated_engine: Engine) -> None:
    first = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    plan = PlanForm(None, day(-10).isoformat(), None, {"energy": "2000"}, make_default=True)
    second = plans.create(migrated_engine, USER, plan, NOW)
    assert defaults(migrated_engine) == [second] and first != second


def test_set_default_is_idempotent_and_moves_the_flag(migrated_engine: Engine) -> None:
    first = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    second = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    assert plans.set_default(migrated_engine, USER, second).is_default
    assert plans.set_default(migrated_engine, USER, second).is_default
    assert defaults(migrated_engine) == [second]
    plans.set_default(migrated_engine, USER, first)
    assert defaults(migrated_engine) == [first]


def test_set_default_refuses_unknown_foreign_and_deleted_plans(migrated_engine: Engine) -> None:
    keep = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    gone = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    plans.delete(migrated_engine, USER, gone, NOW, TODAY)
    for call in (
        lambda: plans.set_default(migrated_engine, OTHER, keep),
        lambda: plans.set_default(migrated_engine, USER, 999),
        lambda: plans.set_default(migrated_engine, USER, gone),
    ):
        with pytest.raises(NotFoundError):
            call()
    assert defaults(migrated_engine) == [keep]


def test_the_judging_plan_follows_the_default_and_the_latest_start(migrated_engine: Engine) -> None:
    long_plan = plans.create(migrated_engine, USER, form(day(-60), energy="2200"), NOW)
    short_plan = plans.create(migrated_engine, USER, form(day(-10), day(10), energy="1800"), NOW)
    assert plans.active_on(migrated_engine, USER, day(0)).id == long_plan  # type: ignore[union-attr]
    plans.set_default(migrated_engine, USER, short_plan)
    assert plans.active_on(migrated_engine, USER, day(0)).id == short_plan  # type: ignore[union-attr]
    assert plans.active_on(migrated_engine, USER, day(20)).id == long_plan  # type: ignore[union-attr]


def test_invalid_input_reports_every_problem_and_writes_nothing(migrated_engine: Engine) -> None:
    found = codes(
        lambda: plans.create(
            migrated_engine, USER, PlanForm(None, "nope", None, {"energy": "", "protein": "5000"}), NOW
        )
    )
    assert {("start", "bad_date"), ("energy", "required")} <= found
    assert rows(migrated_engine) == []


def test_update_rewrites_the_plan_and_accepts_overlap_keeping_the_default(migrated_engine: Engine) -> None:
    a = plans.create(migrated_engine, USER, form(day(-30)), NOW)
    b = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    assert plans.update(migrated_engine, USER, b, form(day(-8), energy="2400")).targets.of("energy") == 2400
    assert plans.update(migrated_engine, USER, b, form(day(-15))).start == day(-15)  # overlaps a: accepted
    assert plans.get(migrated_engine, USER, a).end is None
    assert defaults(migrated_engine) == [a]


def test_a_past_day_is_judged_against_the_plan_active_that_day(migrated_engine: Engine) -> None:
    plans.create(migrated_engine, USER, form(day(-30), day(-11), energy="2000"), NOW)
    plans.create(migrated_engine, USER, form(day(-10), energy="2600"), NOW)
    eaten = Amounts({"energy": 2300}, frozenset())
    old = plans.day_plan(migrated_engine, USER, day(-20), eaten)
    new = plans.day_plan(migrated_engine, USER, day(-5), eaten)
    assert (old.judgements[0].target, old.judgements[0].state) == (2000, "exceeded")
    assert (new.judgements[0].target, new.judgements[0].state) == (2600, "remaining")
    none = plans.day_plan(migrated_engine, USER, day(-40), eaten)
    assert none.plan is None and none.judgements == ()


def test_active_on_at_the_bounds(migrated_engine: Engine) -> None:
    plan_id = plans.create(migrated_engine, USER, form(day(-5), day(-1)), NOW)
    assert plans.active_on(migrated_engine, USER, day(-6)) is None
    assert plans.active_on(migrated_engine, USER, day(-5)).id == plan_id  # type: ignore[union-attr]
    assert plans.active_on(migrated_engine, USER, day(-1)).id == plan_id  # type: ignore[union-attr]
    assert plans.active_on(migrated_engine, USER, day(0)) is None


def test_plans_between_returns_every_plan_sharing_a_day_and_plan_on_picks_per_day(
    migrated_engine: Engine,
) -> None:
    a = plans.create(migrated_engine, USER, form(day(-30), day(-11)), NOW)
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
    plans.delete(migrated_engine, USER, b, NOW, TODAY)
    stored = rows(migrated_engine)
    assert len(stored) == 2 and stored[1].deleted_at is not None
    assert plans.active_on(migrated_engine, USER, day(-5)) is None
    assert plans.plans_page(migrated_engine, USER, TODAY).current == ()
    plans.create(migrated_engine, USER, form(day(-10), energy="1800"), NOW)  # the period is free again
    with pytest.raises(NotFoundError):
        plans.get(migrated_engine, USER, b)
    with pytest.raises(NotFoundError):
        plans.delete(migrated_engine, USER, b, NOW, TODAY)
    assert plans.get(migrated_engine, USER, a).end == day(-11)


def test_unknown_and_foreign_plans_are_not_found(migrated_engine: Engine) -> None:
    plan_id = plans.create(migrated_engine, USER, form(day(0)), NOW)
    for call in (
        lambda: plans.get(migrated_engine, OTHER, plan_id),
        lambda: plans.get(migrated_engine, USER, 999),
        lambda: plans.update(migrated_engine, OTHER, plan_id, form(day(0))),
        lambda: plans.update(migrated_engine, USER, 999, form(day(0))),
        lambda: plans.delete(migrated_engine, OTHER, plan_id, NOW, TODAY),
    ):
        with pytest.raises(NotFoundError):
            call()
    assert plans.active_on(migrated_engine, OTHER, day(0)) is None
    assert rows(migrated_engine)[0].deleted_at is None


def test_each_user_has_their_own_default(migrated_engine: Engine) -> None:
    plans.create(migrated_engine, OTHER, form(day(0)), NOW)
    plans.create(migrated_engine, USER, form(day(0)), NOW)
    assert [r.is_default for r in rows(migrated_engine)] == [True, True]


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
    assert plans.new_form(migrated_engine, USER, day(-10)).closes is None  # equal starts: nothing to close
    assert not view.first_plan and empty.first_plan


def test_a_start_inside_an_open_plan_with_an_end_closes_it_when_asked(migrated_engine: Engine) -> None:
    first = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    plan = PlanForm(None, day(-5).isoformat(), day(-3).isoformat(), {"energy": "2200"}, close_previous=True)
    plans.create(migrated_engine, USER, plan, NOW)
    assert plans.get(migrated_engine, USER, first).end == day(-6)


def test_deleting_the_default_hands_it_to_todays_judging_plan_else_the_latest_start(
    migrated_engine: Engine,
) -> None:
    default = plans.create(migrated_engine, USER, form(day(-60)), NOW)
    past = plans.create(migrated_engine, USER, form(day(-40), day(-30)), NOW)
    current = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    future = plans.create(migrated_engine, USER, form(day(40)), NOW)
    preview = plans.delete_preview(migrated_engine, USER, default, TODAY)
    assert preview is not None and preview.id == current
    assert plans.delete_preview(migrated_engine, USER, current, TODAY) is None  # not the default
    plans.delete(migrated_engine, USER, default, NOW, TODAY)
    assert defaults(migrated_engine) == [current]
    plans.delete(migrated_engine, USER, current, NOW, TODAY)
    assert defaults(migrated_engine) == [future]  # none covers today: latest start
    plans.delete(migrated_engine, USER, future, NOW, TODAY)
    assert defaults(migrated_engine) == [past]
    plans.delete(migrated_engine, USER, past, NOW, TODAY)
    assert defaults(migrated_engine) == []
    again = plans.create(migrated_engine, USER, form(day(0)), NOW)
    assert defaults(migrated_engine) == [again]


def test_a_non_default_delete_keeps_the_default(migrated_engine: Engine) -> None:
    default = plans.create(migrated_engine, USER, form(day(-60)), NOW)
    other = plans.create(migrated_engine, USER, form(day(-10)), NOW)
    plans.delete(migrated_engine, USER, other, NOW, TODAY)
    assert defaults(migrated_engine) == [default]


def test_plans_page_lists_overlaps_and_the_plan_judging_today(migrated_engine: Engine) -> None:
    wide = plans.create(migrated_engine, USER, form(day(-60)), NOW)
    short = plans.create(migrated_engine, USER, form(day(-10), day(10)), NOW)
    alone = plans.create(migrated_engine, USER, form(day(-90), day(-80)), NOW)
    page = plans.plans_page(migrated_engine, USER, TODAY)
    assert page.judging_today is not None and page.judging_today.id == wide
    assert [p.id for p in page.overlaps[wide]] == [short] and [p.id for p in page.overlaps[short]] == [wide]
    assert alone not in page.overlaps
    single = plans.plans_page(migrated_engine, OTHER, TODAY)
    assert single.judging_today is None and single.overlaps == {}


def test_the_day_plan_shows_the_chosen_plan_but_judges_with_the_default(migrated_engine: Engine) -> None:
    a = plans.create(migrated_engine, USER, form(day(-60), energy="2200"), NOW)
    b = plans.create(migrated_engine, USER, form(day(-10), day(10), energy="1800"), NOW)
    eaten = Amounts({"energy": 2000}, frozenset())
    judged = plans.day_plan(migrated_engine, USER, day(0), eaten)
    assert judged.plan.id == a and judged.is_judging  # type: ignore[union-attr]
    assert [c.id for c in judged.choices] == [a, b]
    shown = plans.day_plan(migrated_engine, USER, day(0), eaten, shown_id=b)
    assert shown.plan.id == b and shown.judging.id == a and not shown.is_judging  # type: ignore[union-attr]
    assert shown.judgements[0].target == 1800
    for ignored in (999, 0):
        assert plans.day_plan(migrated_engine, USER, day(0), eaten, shown_id=ignored).plan.id == a  # type: ignore[union-attr]
    outside = plans.day_plan(migrated_engine, USER, day(20), eaten, shown_id=b)
    assert outside.plan.id == a and len(outside.choices) == 1  # type: ignore[union-attr]
    assert plans.set_default(migrated_engine, USER, b) is not None
    assert plans.day_plan(migrated_engine, USER, day(0), eaten).plan.id == b  # type: ignore[union-attr]
