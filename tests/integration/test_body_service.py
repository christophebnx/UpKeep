"""Body operations on a real database (B1, D-110 to D-113): create, update, delete, pages,
trend, composition, coherence, list pages, chart series, goals reading."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import body
from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.services import body as service
from upkeep.services import goals
from upkeep.services.body import MeasurementForm
from upkeep.services.goals import GoalForm
from upkeep.storage import schema

USER = 1
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
TODAY = "2026-12-16"


def add(engine: Engine, key: str, value: str, day: str = TODAY, user: int = USER, **extra: str) -> int:
    return service.create(
        engine, user, key, MeasurementForm(value=value, measured_on=day, **extra), TODAY, NOW
    )


def day(offset: int) -> str:
    return (date.fromisoformat(TODAY) - timedelta(days=offset)).isoformat()


def test_create_update_delete_keep_the_row(migrated_engine: Engine) -> None:
    row_id = add(migrated_engine, "body.weight", "99,4", method="scale", confidence="high")
    view = service.get_detail(migrated_engine, USER, row_id)
    assert (view.value, view.provenance.method, view.provenance.confidence) == (99_400, "scale", "high")
    updated = service.update(
        migrated_engine, USER, row_id, MeasurementForm("98,8", day(1), "", "", "note"), TODAY
    )
    assert (updated.metric_key, updated.value, updated.measured_on, updated.note) == (
        "body.weight",
        98_800,
        day(1),
        "note",
    )
    assert updated.provenance.is_unknown
    service.delete(migrated_engine, USER, row_id, NOW)
    with migrated_engine.connect() as connection:
        stored = connection.execute(sa.select(schema.body_measurement.c.deleted_at)).scalar_one()
    assert stored == "2026-12-16T09:00:00Z"
    with pytest.raises(NotFoundError):
        service.get_detail(migrated_engine, USER, row_id)
    assert service.body_page(migrated_engine, USER, TODAY).is_empty
    assert service.measurements_page(migrated_engine, USER).count == 0
    assert service.chart_data(migrated_engine, USER, "body.weight") == ()


def test_foreign_unknown_and_invalid(migrated_engine: Engine) -> None:
    row_id = add(migrated_engine, "body.weight", "99")
    for call in (
        lambda: service.get_detail(migrated_engine, 2, row_id),
        lambda: service.update(migrated_engine, 2, row_id, MeasurementForm("90", TODAY), TODAY),
        lambda: service.delete(migrated_engine, 2, row_id, NOW),
        lambda: service.get_detail(migrated_engine, USER, 999),
        lambda: service.chart_data(migrated_engine, USER, "body.waist"),
    ):
        with pytest.raises(NotFoundError):
            call()
    with pytest.raises(CatalogError):
        add(migrated_engine, "performance.e1rm", "90")
    with pytest.raises(CatalogError):
        add(migrated_engine, "body.weight", "")


def test_page_latest_trend_quick_form_and_composition(migrated_engine: Engine) -> None:
    assert service.body_page(migrated_engine, USER, TODAY).quick.text == ""
    add(migrated_engine, "body.weight", "100", day(1))
    one = service.body_page(migrated_engine, USER, TODAY)
    assert one.latest[0].trend is None and one.latest[0].trend_pending
    add(migrated_engine, "body.weight", "99,4", TODAY)
    add(migrated_engine, "body.weight", "99,6", TODAY)
    add(migrated_engine, "body.body_fat", "31", TODAY)
    add(migrated_engine, "body.waist", "95,5", TODAY)
    page = service.body_page(migrated_engine, USER, TODAY)
    assert [item.metric_key for item in page.latest] == ["body.weight", "body.body_fat", "body.waist"]
    weight = page.latest[0]
    assert weight.value == 99_600 and weight.trend == 99_950  # day mean 99 500, one step of 0,1
    assert page.latest[1].trend_pending and page.latest[2].trend is None and not page.latest[2].trend_pending
    assert (page.quick.text, page.quick.has_today, page.quick.last_value) == ("99,6", True, 99_600)
    assert page.composition is not None
    assert page.composition.composition.weight_g == 99_950
    assert page.composition.composition.body_fat_tenths == 310
    assert (
        page.chart is not None
        and page.chart.days == 2
        and page.chart_choices == ("body.weight", "body.body_fat")
    )
    assert (
        service.body_page(migrated_engine, USER, TODAY, "body.body_fat").chart.metric_key == "body.body_fat"
    )  # type: ignore[union-attr]
    assert service.body_page(migrated_engine, USER, TODAY, "body.waist").chart.metric_key == "body.weight"  # type: ignore[union-attr]


def test_step_moves_one_increment_and_keeps_unreadable_text(migrated_engine: Engine) -> None:
    del migrated_engine
    assert service.step("body.weight", "99,4", "down") == "99,3"
    assert service.step("body.weight", "99,4", "up") == "99,5"
    assert service.step("body.weight", "", "up") == "0,1"
    assert service.step("body.weight", "", "down") == ""
    assert service.step("body.weight", "abc", "up") == "abc"
    with pytest.raises(CatalogError):
        service.step("performance.e1rm", "1", "up")


def test_day_value_is_the_mean_of_the_day(migrated_engine: Engine) -> None:
    add(migrated_engine, "body.weight", "99")
    add(migrated_engine, "body.weight", "100")
    assert service.day_value(migrated_engine, USER, "body.weight", TODAY) == 99_500
    assert service.day_value(migrated_engine, USER, "body.weight", day(3)) is None


def test_coherence_from_trends_and_goals(migrated_engine: Engine) -> None:
    add(migrated_engine, "body.weight", "100")
    add(migrated_engine, "body.body_fat", "31")
    assert service.body_page(migrated_engine, USER, TODAY).coherence.state == body.MISSING_GOAL
    goals.create(migrated_engine, USER, "body.weight", GoalForm(target="85"), TODAY, NOW)
    goals.create(migrated_engine, USER, "body.body_fat", GoalForm(target="20"), TODAY, NOW)
    page = service.body_page(migrated_engine, USER, TODAY)
    assert page.coherence.state == body.COHERENT
    assert (page.coherence.weight_change_g, page.coherence.fat_change_g) == (-15_000, -14_000)
    goals.create(
        migrated_engine, USER, "body.body_fat", GoalForm(target="12", deadline="2027-03-16"), TODAY, NOW
    )
    # the goal with a deadline comes first
    assert service.body_page(migrated_engine, USER, TODAY).coherence.state == body.LEAN_GAIN_TOO_FAST


def test_active_goals_order_and_exclusions(migrated_engine: Engine) -> None:
    late = goals.create(
        migrated_engine, USER, "body.weight", GoalForm(target="85", deadline="2027-06-01"), TODAY, NOW
    )
    soon = goals.create(
        migrated_engine, USER, "body.weight", GoalForm(target="90", deadline="2027-01-01"), TODAY, NOW
    )
    none = goals.create(migrated_engine, USER, "body.weight", GoalForm(target="80"), TODAY, NOW)
    reached = goals.create(migrated_engine, USER, "body.body_fat", GoalForm(target="20"), TODAY, NOW)
    gone = goals.create(migrated_engine, USER, "body.body_fat", GoalForm(target="18"), TODAY, NOW)
    goals.create(migrated_engine, USER, "body.waist", GoalForm(target="90"), TODAY, NOW)
    goals.set_status(migrated_engine, USER, reached, "reached", NOW)
    goals.delete(migrated_engine, USER, gone, NOW)
    found = goals.active_goals(migrated_engine, USER, ("body.weight", "body.body_fat"))
    assert [goal.id for goal in found] == [soon, late, none]
    assert goals.active_goals(migrated_engine, 2, ("body.weight",)) == []


def test_list_pages_by_month(migrated_engine: Engine) -> None:
    for index in range(55):
        add(migrated_engine, "body.weight", "90", day(index))
    add(migrated_engine, "body.waist", "90")
    first = service.measurements_page(migrated_engine, USER)
    assert first.count == 50 and first.next_before is not None and not first.continues_month
    second = service.measurements_page(migrated_engine, USER, before_id=first.next_before)
    assert second.count == 6 and second.next_before is None
    assert second.continues_month == (first.months[-1].key == second.months[0].key)
    only = service.measurements_page(migrated_engine, USER, metric_key="body.waist")
    assert only.count == 1
    with pytest.raises(CatalogError):
        service.measurements_page(migrated_engine, USER, metric_key="nutrition.energy")


def test_chart_series_points_and_trend(migrated_engine: Engine) -> None:
    add(migrated_engine, "body.weight", "100", day(2))
    one = service.chart_data(migrated_engine, USER, "body.weight")
    assert [item.kind for item in one] == ["points"]
    add(migrated_engine, "body.weight", "99", day(0))
    two = service.chart_data(migrated_engine, USER, "body.weight")
    assert [item.kind for item in two] == ["points", "line"]
    assert two[1].points[0].value == 100_000 and two[1].points[1].value == round(100_000 - 0.19 * 1_000)
