"""Recipe operations on a real database (N3, D-140, D-141)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.services import foods, recipes
from upkeep.services.foods import FoodForm
from upkeep.services.recipes import RecipeForm
from upkeep.storage import schema

USER = 1
OTHER = 2
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)


def food(engine: Engine, name: str, energy: str = "100", user: int = USER, **more: str) -> int:
    return foods.create(engine, user, FoodForm(name, "raw", None, {"energy": energy, **more}), NOW)


def codes(call: object) -> set[tuple[str, str]]:
    with pytest.raises(CatalogError) as caught:
        call()  # type: ignore[operator]
    return {(p.field, p.code) for p in caught.value.problems}


@pytest.fixture
def recipe(migrated_engine: Engine) -> int:
    return recipes.create(migrated_engine, USER, RecipeForm("Bolognaise", "4", None), NOW)


def test_create_writes_a_food_row_and_a_recipe_row_with_no_stored_nutrients(
    migrated_engine: Engine, recipe: int
) -> None:
    with migrated_engine.connect() as connection:
        row = connection.execute(sa.select(schema.food).where(schema.food.c.id == recipe)).one()
        count = connection.execute(sa.select(sa.func.count()).select_from(schema.recipe)).scalar_one()
    assert (row.name, row.source, row.energy, row.state, row.confidence) == (
        "Bolognaise",
        "manual",
        None,
        None,
        None,
    )
    assert count == 1
    view = recipes.get(migrated_engine, USER, recipe)
    assert (view.servings, view.cooked_grams, view.items, view.origin) == (4, None, (), recipes.ORIGIN_SUM)
    assert view.whole.values["energy"] == 0 and "energy" in view.whole.incomplete


def test_create_validates_and_writes_nothing_on_refusal(migrated_engine: Engine) -> None:
    assert codes(lambda: recipes.create(migrated_engine, USER, RecipeForm("", "0", "60000"), NOW)) == {
        ("name", "required"),
        ("servings", "servings_range"),
        ("cooked_grams", "cooked_weight_too_large"),
    }
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.food)).scalar_one() == 0


def test_the_name_is_shared_with_foods_both_ways(migrated_engine: Engine, recipe: int) -> None:
    assert codes(lambda: recipes.create(migrated_engine, USER, RecipeForm("bolognaise", "2", None), NOW)) == {
        ("name", "recipe_name_taken")
    }
    food(migrated_engine, "Pâtes")
    assert codes(lambda: recipes.create(migrated_engine, USER, RecipeForm("PATES", "2", None), NOW)) == {
        ("name", "recipe_name_taken")
    }
    with pytest.raises(CatalogError):
        food(migrated_engine, "Bolognaise")
    other = recipes.create(migrated_engine, OTHER, RecipeForm("Bolognaise", "2", None), NOW)  # another user
    assert other != recipe


def test_update_changes_servings_and_cooked_weight_and_keeps_the_name_free_for_itself(
    migrated_engine: Engine, recipe: int
) -> None:
    recipes.update(migrated_engine, USER, recipe, RecipeForm("Bolognaise", "6", "1200"))
    view = recipes.get(migrated_engine, USER, recipe)
    assert (view.servings, view.cooked_grams, view.total_grams, view.origin) == (
        6,
        1200,
        1200,
        recipes.ORIGIN_COOKED,
    )
    recipes.update(migrated_engine, USER, recipe, RecipeForm("Bolognaise", "6", ""))
    assert recipes.get(migrated_engine, USER, recipe).cooked_grams is None
    recipes.update(migrated_engine, USER, recipe, RecipeForm("Bolo", "6", ""))
    assert recipes.get(migrated_engine, USER, recipe).name == "Bolo"
    other = recipes.create(migrated_engine, USER, RecipeForm("Chili", "2", None), NOW)
    assert codes(lambda: recipes.update(migrated_engine, USER, other, RecipeForm("bolo", "2", None))) == {
        ("name", "recipe_name_taken")
    }


def test_items_add_update_and_soft_remove(migrated_engine: Engine, recipe: int) -> None:
    beef = food(migrated_engine, "Boeuf haché", "250")
    tomato = food(migrated_engine, "Tomate", "20")
    first = recipes.add_item(migrated_engine, USER, recipe, beef, "500")
    second = recipes.add_item(migrated_engine, USER, recipe, tomato, "400")
    view = recipes.get(migrated_engine, USER, recipe)
    assert [(i.name, i.grams) for i in view.items] == [("Boeuf haché", 500), ("Tomate", 400)]
    assert view.items[0].amounts.values["energy"] == 1250
    assert view.whole.values["energy"] == 1330 and view.per_serving.values["energy"] == 333  # 332,5 half up
    assert view.per_100g.values["energy"] == 148  # 1330 / 9 = 147,8
    assert (view.total_grams, view.serving_grams) == (900, 225)
    recipes.update_item(migrated_engine, USER, recipe, first, "600")
    assert recipes.get(migrated_engine, USER, recipe).whole.values["energy"] == 1580
    recipes.remove_item(migrated_engine, USER, recipe, second, NOW)
    assert [i.id for i in recipes.get(migrated_engine, USER, recipe).items] == [first]
    with migrated_engine.connect() as connection:
        rows = connection.execute(sa.select(schema.recipe_item).order_by(schema.recipe_item.c.id)).all()
    assert len(rows) == 2 and rows[1].deleted_at is not None and rows[0].deleted_at is None
    assert [r.position for r in rows] == sorted(r.position for r in rows)
    # a removed ingredient can be added again
    recipes.add_item(migrated_engine, USER, recipe, tomato, "100")
    assert len(recipes.get(migrated_engine, USER, recipe).items) == 2


def test_item_refusals(migrated_engine: Engine, recipe: int) -> None:
    beef = food(migrated_engine, "Boeuf haché")
    other_recipe = recipes.create(migrated_engine, USER, RecipeForm("Autre", "2", None), NOW)
    old = food(migrated_engine, "Vieux")
    foods.set_archived(migrated_engine, USER, old, NOW)
    recipes.add_item(migrated_engine, USER, recipe, beef, "100")
    assert codes(lambda: recipes.add_item(migrated_engine, USER, recipe, beef, "50")) == {
        ("grams", "ingredient_taken")
    }
    assert codes(lambda: recipes.add_item(migrated_engine, USER, recipe, other_recipe, "50")) == {
        ("grams", "ingredient_is_recipe")
    }
    assert codes(lambda: recipes.add_item(migrated_engine, USER, recipe, old, "50")) == {
        ("grams", "food_archived")
    }
    for bad, code in (("0", "must_be_positive"), ("20001", "ingredient_too_large"), ("", "required")):
        assert codes(
            lambda bad=bad: recipes.add_item(
                migrated_engine, USER, recipe, food(migrated_engine, f"N{bad}"), bad
            )
        ) == {("grams", code)}
    assert len(recipes.get(migrated_engine, USER, recipe).items) == 1


def test_an_archived_recipe_refuses_edits_but_stays_readable(migrated_engine: Engine, recipe: int) -> None:
    beef = food(migrated_engine, "Boeuf haché")
    item = recipes.add_item(migrated_engine, USER, recipe, beef, "100")
    recipes.set_archived(migrated_engine, USER, recipe, NOW)
    assert recipes.get(migrated_engine, USER, recipe).archived
    for call in (
        lambda: recipes.update(migrated_engine, USER, recipe, RecipeForm("X", "2", None)),
        lambda: recipes.add_item(migrated_engine, USER, recipe, food(migrated_engine, "Y"), "10"),
        lambda: recipes.update_item(migrated_engine, USER, recipe, item, "10"),
        lambda: recipes.remove_item(migrated_engine, USER, recipe, item, NOW),
    ):
        with pytest.raises(CatalogError):
            call()
    assert [r.id for r in recipes.list_recipes(migrated_engine, USER)] == []
    assert [r.id for r in recipes.list_recipes(migrated_engine, USER, archived=True)] == [recipe]
    recipes.set_archived(migrated_engine, USER, recipe, None)
    recipes.update(migrated_engine, USER, recipe, RecipeForm("X", "2", None))
    assert [r.name for r in recipes.list_recipes(migrated_engine, USER)] == ["X"]


def test_an_archived_ingredient_stays_in_the_recipe_with_its_tag(
    migrated_engine: Engine, recipe: int
) -> None:
    beef = food(migrated_engine, "Boeuf haché", "250")
    recipes.add_item(migrated_engine, USER, recipe, beef, "100")
    foods.set_archived(migrated_engine, USER, beef, NOW)
    view = recipes.get(migrated_engine, USER, recipe)
    assert view.items[0].archived and view.whole.values["energy"] == 250


def test_foreign_and_unknown_ids_are_not_found(migrated_engine: Engine, recipe: int) -> None:
    beef = food(migrated_engine, "Boeuf haché")
    plain = food(migrated_engine, "Tomate")
    item = recipes.add_item(migrated_engine, USER, recipe, beef, "100")
    calls = [
        lambda: recipes.get(migrated_engine, OTHER, recipe),
        lambda: recipes.get(migrated_engine, USER, 9999),
        lambda: recipes.get(migrated_engine, USER, plain),  # a food is not a recipe
        lambda: recipes.update(migrated_engine, OTHER, recipe, RecipeForm("X", "2", None)),
        lambda: recipes.set_archived(migrated_engine, OTHER, recipe, NOW),
        lambda: recipes.add_item(migrated_engine, OTHER, recipe, beef, "10"),
        lambda: recipes.add_item(migrated_engine, USER, recipe, 9999, "10"),
        lambda: recipes.update_item(migrated_engine, USER, recipe, 9999, "10"),
        lambda: recipes.update_item(migrated_engine, OTHER, recipe, item, "10"),
        lambda: recipes.remove_item(migrated_engine, USER, recipe, 9999, NOW),
    ]
    for call in calls:
        with pytest.raises(NotFoundError):
            call()


def test_an_item_of_another_recipe_is_not_found(migrated_engine: Engine, recipe: int) -> None:
    other = recipes.create(migrated_engine, USER, RecipeForm("Autre", "2", None), NOW)
    item = recipes.add_item(migrated_engine, USER, other, food(migrated_engine, "Riz"), "100")
    with pytest.raises(NotFoundError):
        recipes.update_item(migrated_engine, USER, recipe, item, "10")
    with pytest.raises(NotFoundError):
        recipes.remove_item(migrated_engine, USER, recipe, item, NOW)


def test_a_removed_item_cannot_be_edited_twice(migrated_engine: Engine, recipe: int) -> None:
    item = recipes.add_item(migrated_engine, USER, recipe, food(migrated_engine, "Riz"), "100")
    recipes.remove_item(migrated_engine, USER, recipe, item, NOW)
    with pytest.raises(NotFoundError):
        recipes.remove_item(migrated_engine, USER, recipe, item, NOW)


def test_search_finds_a_recipe_by_name_and_alias_and_ingredients_leave_it_out(
    migrated_engine: Engine, recipe: int
) -> None:
    foods.add_alias(migrated_engine, USER, recipe, "bolo")
    by_name = foods.search(migrated_engine, USER, "bolognaise")
    by_alias = foods.search(migrated_engine, USER, "bolo")
    assert [(f.id, f.is_recipe) for f in by_name] == [(recipe, True)]
    assert [f.id for f in by_alias] == [recipe]
    assert foods.search(migrated_engine, USER, "bolo", include_recipes=False) == []
    assert recipes.search_ingredients(migrated_engine, USER, "bolo") == []
    plain = food(migrated_engine, "Bolets")
    assert [f.summary.id for f in recipes.search_ingredients(migrated_engine, USER, "bole")] == [plain]
    assert recipe not in [f.id for f in foods.list_foods(migrated_engine, USER)]


def test_search_ranks_recent_ids_first_among_equals(migrated_engine: Engine) -> None:
    first = food(migrated_engine, "Pomme verte")
    second = food(migrated_engine, "Pomme rouge")
    plain = [f.id for f in foods.search(migrated_engine, USER, "pomme")]
    assert set(plain) == {first, second}
    for last in (first, second):
        assert foods.search(migrated_engine, USER, "pomme", recent=[last])[0].id == last


def test_food_operations_that_do_not_apply_to_a_recipe_are_not_found(
    migrated_engine: Engine, recipe: int
) -> None:
    for call in (
        lambda: foods.get_detail(migrated_engine, USER, recipe),
        lambda: foods.update(migrated_engine, USER, recipe, FoodForm("X", "raw", None, {})),
        lambda: foods.add_portion(migrated_engine, USER, recipe, "une part", "100"),
    ):
        with pytest.raises(NotFoundError):
            call()


def test_aliases_and_archiving_work_on_a_recipe(migrated_engine: Engine, recipe: int) -> None:
    assert foods.add_alias(migrated_engine, USER, recipe, "Bolo") == "Bolo"
    assert [a.alias for a in recipes.get(migrated_engine, USER, recipe).aliases] == ["Bolo"]
    foods.set_archived(migrated_engine, USER, recipe, NOW)
    assert recipes.get(migrated_engine, USER, recipe).archived
    assert foods.search(migrated_engine, USER, "bolo") == []


def test_list_recipes_is_sorted_with_the_energy_of_a_serving(migrated_engine: Engine) -> None:
    b = recipes.create(migrated_engine, USER, RecipeForm("Zeste", "2", None), NOW)
    a = recipes.create(migrated_engine, USER, RecipeForm("Éclair", "2", None), NOW)
    recipes.add_item(migrated_engine, USER, a, food(migrated_engine, "Sucre", "400"), "100")
    summaries = recipes.list_recipes(migrated_engine, USER)
    assert [s.id for s in summaries] == [a, b]
    assert (summaries[0].per_serving.values["energy"], summaries[0].has_items, summaries[1].has_items) == (
        200,
        True,
        False,
    )
    assert recipes.list_recipes(migrated_engine, OTHER) == []


def test_sources_tell_a_food_from_a_recipe_in_one_call(migrated_engine: Engine, recipe: int) -> None:
    from upkeep.domain.foods import Nutrients
    from upkeep.domain.recipes import Composition

    plain = food(migrated_engine, "Riz", "130")
    recipes.add_item(migrated_engine, USER, recipe, plain, "200")
    with migrated_engine.connect() as connection:
        found = foods.sources(connection, USER, [plain, recipe, plain, 9999])
        foreign = foods.sources(connection, OTHER, [plain, recipe])
    assert set(found) == {plain, recipe} and foreign == {}
    assert isinstance(found[plain], Nutrients) and isinstance(found[recipe], Composition)
    assert found[recipe].items[0][1] == 200  # type: ignore[union-attr]
