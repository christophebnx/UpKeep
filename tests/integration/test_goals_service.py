"""Goal operations on a real database (D-103): create, update, status, soft delete, isolation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine
from support.catalog import build_catalog

from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.services import exercises, goals
from upkeep.services.goals import GoalForm
from upkeep.storage import schema

USER = 1
OTHER = 2
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = "2026-11-03"


@pytest.fixture
def ids(migrated_engine: Engine) -> dict[str, int]:
    return build_catalog(migrated_engine, with_templates=False)


def make(engine: Engine, key: str, form: GoalForm, user: int = USER) -> int:
    return goals.create(engine, user, key, form, TODAY, NOW)


def row(engine: Engine, goal_id: int) -> sa.Row:
    with engine.connect() as connection:
        return connection.execute(sa.select(schema.goal).where(schema.goal.c.id == goal_id)).one()


def test_create_stores_canonical_values(migrated_engine: Engine, ids: dict[str, int]) -> None:
    weight = make(migrated_engine, "body.weight", GoalForm(target="85", deadline="2027-06-30"))
    pace = make(
        migrated_engine,
        "performance.best_pace",
        GoalForm(target="6:00", exercise_id=ids["course_exterieure"], min_distance="10", name="10 km en 1 h"),
    )
    stored = row(migrated_engine, weight)
    assert (stored.target_value, stored.comparator, stored.status, stored.deadline) == (
        85000,
        "at_most",
        "active",
        "2027-06-30",
    )
    assert stored.created_at == "2026-11-03T18:04:05Z" and stored.status_changed_at is None
    stored = row(migrated_engine, pace)
    assert (stored.target_value, stored.min_distance_m, stored.exercise_id, stored.name) == (
        360,
        10000,
        ids["course_exterieure"],
        "10 km en 1 h",
    )


def test_create_refuses_unknown_metric_unknown_exercise_and_a_wrong_exercise(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    with pytest.raises(CatalogError) as error:
        make(migrated_engine, "body.height", GoalForm(target="1"))
    assert error.value.problems[0].code == "unknown_metric"
    with pytest.raises(CatalogError) as error:
        make(migrated_engine, "performance.e1rm", GoalForm(target="100", exercise_id=9999))
    assert error.value.problems[0].code == "invalid_choice"
    with pytest.raises(CatalogError) as error:
        make(
            migrated_engine,
            "performance.best_pace",
            GoalForm(target="6:00", exercise_id=ids["developpe_couche_barre"], min_distance="10"),
        )
    assert [p.code for p in error.value.problems] == ["exercise_not_allowed"]
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.goal)).scalar_one() == 0


def test_new_form_lists_only_allowed_non_archived_exercises(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    exercises.set_archived(migrated_engine, USER, ids["course_exterieure"], NOW)

    def names(key: str) -> list[str]:
        view = goals.new_form(migrated_engine, USER, key)
        return [ref.name for group in view.groups for ref in group.exercises]

    assert "Course extérieure" not in names("performance.best_pace")
    assert "Tapis de course" in names("performance.best_pace")
    assert "Développé couché (barre)" in names("performance.e1rm")
    assert "Développé couché (barre)" not in names("performance.best_distance")
    assert goals.new_form(migrated_engine, USER, "body.weight").groups == []
    assert not goals.new_form(migrated_engine, USER, "body.weight").needs_exercise


def test_update_keeps_the_metric_and_an_archived_current_exercise(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    press = ids["developpe_couche_barre"]
    goal_id = make(migrated_engine, "performance.e1rm", GoalForm(target="100", exercise_id=press))
    exercises.set_archived(migrated_engine, USER, press, NOW)
    view = goals.update(migrated_engine, USER, goal_id, GoalForm(target="105", exercise_id=press), TODAY)
    assert (view.target_value, view.exercise_id, view.exercise_archived) == (105000, press, True)
    assert view.metric_key == "performance.e1rm"
    detail = goals.get_detail(migrated_engine, USER, goal_id)
    offered = {ref.name: ref.archived for g in detail.form.groups for ref in g.exercises}
    assert offered["Développé couché (barre)"] is True and offered["Développé couché haltères"] is False
    other = ids["developpe_couche_halteres"]
    exercises.set_archived(migrated_engine, USER, other, NOW)
    with pytest.raises(CatalogError) as error:
        goals.update(migrated_engine, USER, goal_id, GoalForm(target="105", exercise_id=other), TODAY)
    assert error.value.problems[0].code == "exercise_unavailable"


def test_update_accepts_an_unchanged_past_deadline(migrated_engine: Engine) -> None:
    goal_id = make(migrated_engine, "body.weight", GoalForm(target="85", deadline="2026-11-10"))
    later = "2026-12-01"
    unchanged = GoalForm(target="84", deadline="2026-11-10")
    assert goals.update(migrated_engine, USER, goal_id, unchanged, later).deadline == "2026-11-10"
    with pytest.raises(CatalogError):
        goals.update(migrated_engine, USER, goal_id, GoalForm(target="84", deadline="2026-11-11"), later)


def test_status_changes_and_reopening_clears_the_change_time(migrated_engine: Engine) -> None:
    goal_id = make(migrated_engine, "body.weight", GoalForm(target="85"))
    later = NOW + timedelta(days=1)
    assert goals.set_status(migrated_engine, USER, goal_id, "reached", later).status == "reached"
    assert row(migrated_engine, goal_id).status_changed_at == "2026-11-04T18:04:05Z"
    goals.set_status(migrated_engine, USER, goal_id, "abandoned", NOW)
    assert row(migrated_engine, goal_id).status == "abandoned"
    goals.set_status(migrated_engine, USER, goal_id, "active", NOW)
    stored = row(migrated_engine, goal_id)
    assert (stored.status, stored.status_changed_at) == ("active", None)
    with pytest.raises(CatalogError):
        goals.set_status(migrated_engine, USER, goal_id, "done", NOW)


def test_delete_is_soft_and_hides_the_goal(migrated_engine: Engine) -> None:
    goal_id = make(migrated_engine, "body.weight", GoalForm(target="85"))
    goals.delete(migrated_engine, USER, goal_id, NOW)
    assert row(migrated_engine, goal_id).deleted_at == "2026-11-03T18:04:05Z"
    assert all(group.is_empty for group in goals.goals_page(migrated_engine, USER))
    for call in (
        lambda: goals.get_detail(migrated_engine, USER, goal_id),
        lambda: goals.update(migrated_engine, USER, goal_id, GoalForm(target="1"), TODAY),
        lambda: goals.set_status(migrated_engine, USER, goal_id, "reached", NOW),
        lambda: goals.delete(migrated_engine, USER, goal_id, NOW),
    ):
        with pytest.raises(NotFoundError):
            call()


def test_another_users_goal_is_not_found(migrated_engine: Engine) -> None:
    goal_id = make(migrated_engine, "body.weight", GoalForm(target="85"), user=OTHER)
    assert all(group.is_empty for group in goals.goals_page(migrated_engine, USER))
    with pytest.raises(NotFoundError):
        goals.get_detail(migrated_engine, USER, goal_id)
    with pytest.raises(NotFoundError):
        goals.delete(migrated_engine, USER, goal_id, NOW)
    assert row(migrated_engine, goal_id).deleted_at is None


def test_goals_page_groups_by_family(migrated_engine: Engine, ids: dict[str, int]) -> None:
    make(migrated_engine, "body.weight", GoalForm(target="85"))
    make(migrated_engine, "body.body_fat", GoalForm(target="20"))
    make(
        migrated_engine, "performance.e1rm", GoalForm(target="100", exercise_id=ids["developpe_couche_barre"])
    )
    body, performance, nutrition = goals.goals_page(migrated_engine, USER)
    assert (len(body.active), len(performance.active), nutrition.is_empty) == (2, 1, True)
    assert performance.active[0].exercise_name == "Développé couché (barre)"
