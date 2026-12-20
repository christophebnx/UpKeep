"""Food log operations on a real database (N3, D-141 to D-145)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.services import food_log, foods, recipes
from upkeep.services.food_log import EntryInput
from upkeep.services.foods import FoodForm
from upkeep.services.recipes import RecipeForm
from upkeep.storage import schema

USER = 1
OTHER = 2
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
YESTERDAY = TODAY - timedelta(days=1)


def food(engine: Engine, name: str, energy: str = "100", user: int = USER) -> int:
    return foods.create(engine, user, FoodForm(name, "cooked", None, {"energy": energy}), NOW)


def codes(call: object) -> set[tuple[str, str]]:
    with pytest.raises(CatalogError) as caught:
        call()  # type: ignore[operator]
    return {(p.field, p.code) for p in caught.value.problems}


def add(engine: Engine, *inputs: EntryInput, day: date = TODAY) -> list[int]:
    return food_log.add_entries(engine, USER, day, list(inputs), NOW, TODAY)


@pytest.fixture
def lentils(migrated_engine: Engine) -> tuple[int, int]:
    item = food(migrated_engine, "Lentilles vertes, cuites", "116")
    return item, foods.add_portion(migrated_engine, USER, item, "un bol", "200")


@pytest.fixture
def bolo(migrated_engine: Engine, lentils: tuple[int, int]) -> int:
    recipe = recipes.create(migrated_engine, USER, RecipeForm("Bolo", "4", None), NOW)
    recipes.add_item(migrated_engine, USER, recipe, lentils[0], "400")
    recipes.add_item(migrated_engine, USER, recipe, food(migrated_engine, "Huile", "900"), "40")
    return recipe  # 400 g * 1,16 + 40 g * 9 = 824 kcal, 206 per serving


def test_a_portion_chip_stores_its_grams_and_the_totals_follow(
    migrated_engine: Engine, lentils: tuple[int, int]
) -> None:
    (entry,) = add(migrated_engine, EntryInput("lunch", lentils[0], portion_id=lentils[1]))
    view = food_log.day(migrated_engine, USER, TODAY, TODAY)
    lunch = next(m for m in view.meals if m.key == "lunch")
    assert [(e.id, e.grams, e.servings, e.portion_label, e.precision) for e in lunch.entries] == [
        (entry, 200, None, "un bol", "estimated")
    ]
    assert lunch.amounts.values["energy"] == view.totals.values["energy"] == 232
    assert [m.key for m in view.meals] == ["breakfast", "lunch", "snack", "dinner"]
    assert (view.is_today, view.can_log, view.complete, view.previous, view.next) == (
        True, True, False, YESTERDAY, TODAY + timedelta(days=1),
    )  # fmt: skip


def test_an_empty_day_is_four_empty_meals(migrated_engine: Engine) -> None:
    view = food_log.day(migrated_engine, USER, TODAY, TODAY)
    assert all(not m.entries for m in view.meals) and view.totals.values["energy"] == 0


def test_a_future_day_can_be_read_but_not_logged(migrated_engine: Engine, lentils: tuple[int, int]) -> None:
    tomorrow = TODAY + timedelta(days=1)
    assert not food_log.day(migrated_engine, USER, tomorrow, TODAY).can_log
    assert codes(lambda: add(migrated_engine, EntryInput("lunch", lentils[0], grams="1"), day=tomorrow)) == {
        ("date", "date_in_future")
    }
    assert codes(lambda: food_log.set_complete(migrated_engine, USER, tomorrow, True, NOW, TODAY)) == {
        ("date", "date_in_future")
    }


def test_add_entries_is_all_or_nothing(migrated_engine: Engine, lentils: tuple[int, int]) -> None:
    good = EntryInput("lunch", lentils[0], grams="100")
    for bad in (
        EntryInput("lunch", lentils[0], grams="0"),
        EntryInput("brunch", lentils[0], grams="5"),
        EntryInput("lunch", lentils[0]),
    ):
        with pytest.raises(CatalogError):
            add(migrated_engine, good, bad)
    with pytest.raises(NotFoundError):
        add(migrated_engine, good, EntryInput("lunch", 9999, grams="5"))
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.food_entry)).scalar_one() == 0
    assert len(add(migrated_engine, good, good, EntryInput("snack", lentils[0], grams="5"))) == 3
    assert add(migrated_engine) == []


def test_validation_errors(migrated_engine: Engine, lentils: tuple[int, int], bolo: int) -> None:
    food_id, portion = lentils
    other_food = food(migrated_engine, "Riz")
    other_portion = foods.add_portion(migrated_engine, USER, other_food, "une louche", "80")
    gone = foods.add_portion(migrated_engine, USER, food_id, "une cuillère", "15")
    foods.remove_portion(migrated_engine, USER, food_id, gone, NOW)
    empty = recipes.create(migrated_engine, USER, RecipeForm("Vide", "2", None), NOW)
    assert codes(lambda: add(migrated_engine, EntryInput("lunch", empty, servings="1"))) == {
        ("food", "recipe_empty")
    }
    assert codes(lambda: add(migrated_engine, EntryInput("lunch", food_id, servings="1"))) == {
        ("servings", "servings_not_recipe")
    }
    assert (
        codes(lambda: add(migrated_engine, EntryInput("lunch", food_id, grams="10", servings="1"))) != set()
    )
    assert codes(lambda: add(migrated_engine, EntryInput("lunch", food_id, portion_id=gone))) == {
        ("portion", "portion_unavailable")
    }
    with pytest.raises(NotFoundError):  # a portion of another food
        add(migrated_engine, EntryInput("lunch", food_id, portion_id=other_portion))
    with pytest.raises(NotFoundError):
        add(migrated_engine, EntryInput("lunch", food_id, portion_id=9999))
    assert codes(lambda: add(migrated_engine, EntryInput("lunch", bolo, grams="5001"))) == {
        ("grams", "entry_too_large")
    }
    del portion


def test_a_foreign_food_is_not_found(migrated_engine: Engine, lentils: tuple[int, int]) -> None:
    with pytest.raises(NotFoundError):
        food_log.add_entries(
            migrated_engine, OTHER, TODAY, [EntryInput("lunch", lentils[0], grams="5")], NOW, TODAY
        )


def test_an_archived_food_cannot_be_logged_but_stays_in_past_days(
    migrated_engine: Engine, lentils: tuple[int, int]
) -> None:
    (entry,) = add(migrated_engine, EntryInput("lunch", lentils[0], grams="100"), day=YESTERDAY)
    foods.set_archived(migrated_engine, USER, lentils[0], NOW)
    assert codes(lambda: add(migrated_engine, EntryInput("lunch", lentils[0], grams="100"))) == {
        ("food", "food_unavailable")
    }
    past = food_log.day(migrated_engine, USER, YESTERDAY, TODAY)
    shown = next(e for m in past.meals for e in m.entries)
    assert (shown.id, shown.archived, shown.amounts.values["energy"]) == (entry, True, 116)
    assert food_log.recent_foods(migrated_engine, USER, "lunch") == []
    assert food_log.search_foods(migrated_engine, USER, "lentilles", "lunch") == []
    # an existing entry of an archived food can still be edited and deleted
    food_log.update_entry(migrated_engine, USER, entry, EntryInput("dinner", 0, grams="50"), TODAY)
    assert food_log.day(migrated_engine, USER, YESTERDAY, TODAY).totals.values["energy"] == 58
    food_log.delete_entry(migrated_engine, USER, entry, NOW)


def test_soft_delete_keeps_the_row_and_leaves_the_totals(
    migrated_engine: Engine, lentils: tuple[int, int]
) -> None:
    first, second = add(
        migrated_engine,
        EntryInput("lunch", lentils[0], grams="100"),
        EntryInput("lunch", lentils[0], grams="100"),
    )
    change = food_log.delete_entry(migrated_engine, USER, first, NOW)
    assert (change.entry_id, change.date, change.meal, change.name) == (
        first,
        TODAY,
        "lunch",
        "Lentilles vertes, cuites",
    )
    assert food_log.day(migrated_engine, USER, TODAY, TODAY).totals.values["energy"] == 116
    with migrated_engine.connect() as connection:
        rows = connection.execute(sa.select(schema.food_entry.c.id, schema.food_entry.c.deleted_at)).all()
    assert {r.id: r.deleted_at is not None for r in rows} == {first: True, second: False}
    for call in (
        lambda: food_log.delete_entry(migrated_engine, USER, first, NOW),
        lambda: food_log.update_entry(migrated_engine, USER, first, EntryInput("lunch", 0, grams="5"), TODAY),
        lambda: food_log.entry_date(migrated_engine, USER, first),
        lambda: food_log.delete_entry(migrated_engine, OTHER, second, NOW),
        lambda: food_log.delete_entry(migrated_engine, USER, 9999, NOW),
    ):
        with pytest.raises(NotFoundError):
            call()


def test_update_entry_changes_quantity_meal_and_portion(
    migrated_engine: Engine, lentils: tuple[int, int]
) -> None:
    (entry,) = add(migrated_engine, EntryInput("lunch", lentils[0], portion_id=lentils[1]))
    change = food_log.update_entry(
        migrated_engine, USER, entry, EntryInput("dinner", 0, grams="150", precision="weighed"), TODAY
    )
    assert (change.previous_meal, change.meal) == ("lunch", "dinner")
    shown = next(e for m in food_log.day(migrated_engine, USER, TODAY, TODAY).meals for e in m.entries)
    assert (shown.meal, shown.grams, shown.portion_label, shown.precision) == ("dinner", 150, None, "weighed")
    assert codes(
        lambda: food_log.update_entry(migrated_engine, USER, entry, EntryInput("dinner", 0), TODAY)
    ) == {("quantity", "quantity_required")}
    with pytest.raises(NotFoundError):
        food_log.update_entry(migrated_engine, USER, entry, EntryInput("dinner", 0, portion_id=9999), TODAY)
    food_log.update_entry(migrated_engine, USER, entry, EntryInput("dinner", 0, portion_id=lentils[1]), TODAY)
    shown = next(e for m in food_log.day(migrated_engine, USER, TODAY, TODAY).meals for e in m.entries)
    assert (shown.grams, shown.portion_label) == (200, "un bol")


def test_a_portion_edit_does_not_change_a_past_entry_but_a_food_edit_does(
    migrated_engine: Engine, lentils: tuple[int, int]
) -> None:
    add(migrated_engine, EntryInput("lunch", lentils[0], portion_id=lentils[1]), day=YESTERDAY)
    foods.update_portion(migrated_engine, USER, lentils[0], lentils[1], "un bol", "300")
    past = food_log.day(migrated_engine, USER, YESTERDAY, TODAY)
    assert past.totals.values["energy"] == 232  # D-122: the entry stored 200 g
    assert past.meals[1].entries[0].portion_label == "un bol"
    foods.remove_portion(migrated_engine, USER, lentils[0], lentils[1], NOW)
    assert food_log.day(migrated_engine, USER, YESTERDAY, TODAY).meals[1].entries[0].portion_label == "un bol"
    foods.update(
        migrated_engine,
        USER,
        lentils[0],
        FoodForm("Lentilles vertes, cuites", "cooked", None, {"energy": "200"}),
    )
    assert food_log.day(migrated_engine, USER, YESTERDAY, TODAY).totals.values["energy"] == 400  # live facts


def test_a_quarter_of_a_recipe_and_recipe_edits_follow_past_days(
    migrated_engine: Engine, bolo: int, lentils: tuple[int, int]
) -> None:
    add(migrated_engine, EntryInput("dinner", bolo, servings="1"), day=YESTERDAY)
    add(migrated_engine, EntryInput("dinner", bolo, grams="100"), day=TODAY)
    assert food_log.day(migrated_engine, USER, YESTERDAY, TODAY).totals.values["energy"] == 206  # 824 / 4
    assert (
        food_log.day(migrated_engine, USER, TODAY, TODAY).totals.values["energy"] == 187
    )  # 100 g of 440 g: 187,3
    rice = food(migrated_engine, "Riz", "400")
    recipes.add_item(migrated_engine, USER, bolo, rice, "400")  # +1600 kcal, whole = 2424 over 4
    assert (
        food_log.day(migrated_engine, USER, YESTERDAY, TODAY).totals.values["energy"] == 606
    )  # servings: same fraction
    assert (
        food_log.day(migrated_engine, USER, TODAY, TODAY).totals.values["energy"] == 289
    )  # grams follow the density: 2424/840*100
    recipes.update(migrated_engine, USER, bolo, RecipeForm("Bolo", "2", None))
    assert food_log.day(migrated_engine, USER, YESTERDAY, TODAY).totals.values["energy"] == 1212
    del lentils


def test_an_emptied_recipe_shows_partial_zero(migrated_engine: Engine, bolo: int) -> None:
    add(migrated_engine, EntryInput("dinner", bolo, servings="1"))
    for item in recipes.get(migrated_engine, USER, bolo).items:
        recipes.remove_item(migrated_engine, USER, bolo, item.id, NOW)
    totals = food_log.day(migrated_engine, USER, TODAY, TODAY).totals
    assert totals.values["energy"] == 0 and "energy" in totals.incomplete


def test_unknown_nutrients_make_the_day_partial(migrated_engine: Engine) -> None:
    rich = foods.create(
        migrated_engine, USER, FoodForm("Beurre", "as_sold", None, {"energy": "700", "fat": "80"}), NOW
    )
    plain = food(migrated_engine, "Pain", "265")
    add(migrated_engine, EntryInput("lunch", rich, grams="10"), EntryInput("lunch", plain, grams="100"))
    totals = food_log.day(migrated_engine, USER, TODAY, TODAY).totals
    assert "fat" in totals.incomplete and "energy" not in totals.incomplete
    assert totals.values["energy"] == 335 and totals.values["fat"] == 8000


def test_day_completion_marks_unmarks_and_keeps_the_row(migrated_engine: Engine) -> None:
    food_log.set_complete(migrated_engine, USER, YESTERDAY, True, NOW, TODAY)
    assert food_log.day(migrated_engine, USER, YESTERDAY, TODAY).complete
    later = NOW + timedelta(hours=1)
    food_log.set_complete(migrated_engine, USER, YESTERDAY, True, later, TODAY)  # again: rewritten
    food_log.set_complete(migrated_engine, USER, YESTERDAY, False, NOW, TODAY)
    assert not food_log.day(migrated_engine, USER, YESTERDAY, TODAY).complete
    food_log.set_complete(
        migrated_engine, USER, TODAY, False, NOW, TODAY
    )  # unmarking an unmarked day is harmless
    with migrated_engine.connect() as connection:
        rows = connection.execute(sa.select(schema.food_day)).all()
    assert sorted((r.local_date, r.completed_at) for r in rows) == [
        ("2026-11-02", None),
        ("2026-11-03", None),
    ]
    food_log.set_complete(migrated_engine, USER, YESTERDAY, True, NOW, TODAY)
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.food_day)).scalar_one() == 2


def test_day_totals_over_a_range(migrated_engine: Engine, lentils: tuple[int, int], bolo: int) -> None:
    add(
        migrated_engine,
        EntryInput("lunch", lentils[0], grams="100"),
        EntryInput("dinner", bolo, servings="1"),
        day=YESTERDAY,
    )
    (gone,) = add(migrated_engine, EntryInput("lunch", lentils[0], grams="100"), day=TODAY)
    food_log.delete_entry(migrated_engine, USER, gone, NOW)
    food_log.set_complete(migrated_engine, USER, YESTERDAY, True, NOW, TODAY)
    first = YESTERDAY - timedelta(days=2)
    found = food_log.day_totals(migrated_engine, USER, first, TODAY)
    assert list(found) == [first + timedelta(days=i) for i in range(4)]
    assert (
        found[YESTERDAY].amounts.values["energy"],
        found[YESTERDAY].complete,
        found[YESTERDAY].entry_count,
    ) == (322, True, 2)
    assert (found[TODAY].amounts.values["energy"], found[TODAY].complete, found[TODAY].entry_count) == (
        0,
        False,
        0,
    )
    assert found[first].entry_count == 0
    assert list(food_log.day_totals(migrated_engine, USER, TODAY, TODAY)) == [TODAY]
    assert food_log.day_totals(migrated_engine, USER, TODAY, YESTERDAY) == {}
    assert food_log.day_totals(migrated_engine, OTHER, first, TODAY)[YESTERDAY].entry_count == 0
    assert found[YESTERDAY].amounts == food_log.day(migrated_engine, USER, YESTERDAY, TODAY).totals


def test_recent_foods_are_the_meals_own_first_and_feed_the_search(
    migrated_engine: Engine, lentils: tuple[int, int]
) -> None:
    rice = food(migrated_engine, "Riz basmati")
    pasta = food(migrated_engine, "Riz complet")
    add(
        migrated_engine, EntryInput("dinner", rice, grams="100"), EntryInput("lunch", lentils[0], grams="100")
    )
    add(migrated_engine, EntryInput("dinner", pasta, grams="100"))
    recent = food_log.recent_foods(migrated_engine, USER, "lunch")
    assert [f.name for f in recent] == ["Lentilles vertes, cuites", "Riz complet", "Riz basmati"]
    assert [c.label for c in recent[0].chips] == ["un bol"] and recent[0].energy == 116
    assert [f.name for f in food_log.recent_foods(migrated_engine, USER, "dinner", limit=1)] == [
        "Riz complet"
    ]
    assert food_log.recent_foods(migrated_engine, OTHER, "lunch") == []
    # equal matches: the recently eaten one first
    assert food_log.search_foods(migrated_engine, USER, "riz", "dinner")[0].id == pasta
    assert food_log.search_foods(migrated_engine, USER, "  ", "lunch") == recent
    assert food_log.search_foods(migrated_engine, USER, "introuvable", "lunch") == []


def test_a_recipe_is_offered_with_one_serving_energy_and_no_chips(migrated_engine: Engine, bolo: int) -> None:
    (hit,) = food_log.search_foods(migrated_engine, USER, "bolo", "dinner")
    assert (hit.id, hit.is_recipe, hit.energy, hit.chips) == (bolo, True, 206, ())


def test_entry_form_has_no_write_and_follows_steppers(
    migrated_engine: Engine, lentils: tuple[int, int], bolo: int
) -> None:
    food_id, portion = lentils
    form = food_log.entry_form(migrated_engine, USER, food_id, None, {}, None)
    assert (form.grams, form.servings, form.precision, form.portion_id) == ("100", None, "estimated", None)
    assert (
        food_log.entry_form(migrated_engine, USER, food_id, None, {"grams": "100"}, "grams:up").grams == "110"
    )
    chosen = food_log.entry_form(migrated_engine, USER, food_id, None, {"grams": "100"}, None, portion)
    assert (chosen.grams, chosen.portion_id, chosen.count, chosen.count_grams) == (None, portion, "1", 200)
    recipe_form = food_log.entry_form(migrated_engine, USER, bolo, None, {}, "servings:up")
    assert (recipe_form.servings, recipe_form.grams, recipe_form.is_recipe) == ("1,50", None, True)
    (entry,) = add(migrated_engine, EntryInput("snack", food_id, grams="150", precision="weighed"))
    edit = food_log.entry_form(migrated_engine, USER, food_id, entry, {}, None)
    assert (edit.grams, edit.precision, edit.meal, edit.entry_id) == ("150", "weighed", "snack", entry)
    with pytest.raises(NotFoundError):
        food_log.entry_form(migrated_engine, USER, bolo, entry, {}, None)  # entry of another food
    with pytest.raises(NotFoundError):
        food_log.entry_form(migrated_engine, USER, 9999, None, {}, None)
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.food_entry)).scalar_one() == 1
