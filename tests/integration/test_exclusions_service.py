"""Food exclusion operations on a real database (N4, D-153): create, kinds, removal and `matches`."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.engine import Engine

from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.services import exclusions, foods, recipes
from upkeep.services.exclusions import ExclusionForm
from upkeep.services.foods import FoodForm
from upkeep.services.recipes import RecipeForm
from upkeep.storage import db, schema

USER = 1
OTHER = 2
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)


def food(engine: Engine, name: str, user: int = USER) -> int:
    return foods.create(engine, user, FoodForm(name, "cooked", None, {"energy": "100"}), NOW)


def codes(call: object) -> set[tuple[str, str]]:
    with pytest.raises(CatalogError) as caught:
        call()  # type: ignore[operator]
    return {(p.field, p.code) for p in caught.value.problems}


def add(engine: Engine, *, food_id: int | None = None, term: str | None = None, kind: str = "refused") -> int:
    return exclusions.create(engine, USER, ExclusionForm(food_id, term, kind), NOW).id


def matches(engine: Engine, *ids: int) -> dict[int, tuple[str, int, str | None]]:
    with db.read_transaction(engine) as connection:
        found = exclusions.matches(connection, USER, list(ids))
    return {i: (m.kind, m.exclusion_id, m.via) for i, m in found.items()}


def test_exclude_a_food_and_list_it(migrated_engine: Engine) -> None:
    lardons = food(migrated_engine, "Lardons")
    view = exclusions.create(migrated_engine, USER, ExclusionForm(lardons, None, "refused"), NOW)
    assert (view.food_name, view.kind, view.term, view.archived, view.is_recipe) == (
        "Lardons",
        "refused",
        None,
        False,
        False,
    )
    assert [e.id for e in exclusions.list_exclusions(migrated_engine, USER)] == [view.id]
    assert view.target == "Lardons"


def test_exclude_a_term_keeps_it_as_typed(migrated_engine: Engine) -> None:
    view = exclusions.create(migrated_engine, USER, ExclusionForm(None, "  Porc  ", "limited"), NOW)
    assert (view.term, view.food_id, view.target) == ("Porc", None, "Porc")


def test_duplicates_by_food_and_by_normalised_term_are_refused(migrated_engine: Engine) -> None:
    lardons = food(migrated_engine, "Lardons")
    add(migrated_engine, food_id=lardons)
    add(migrated_engine, term="Côte de porc")
    assert ("food_id", "exclusion_taken") in codes(
        lambda: exclusions.create(migrated_engine, USER, ExclusionForm(lardons, None, "limited"), NOW)
    )
    assert ("term", "exclusion_taken") in codes(
        lambda: exclusions.create(migrated_engine, USER, ExclusionForm(None, "COTE DE PORC", "limited"), NOW)
    )
    assert len(exclusions.list_exclusions(migrated_engine, USER)) == 2


def test_invalid_forms_are_refused(migrated_engine: Engine) -> None:
    lardons = food(migrated_engine, "Lardons")
    assert ("term", "exclusion_target_required") in codes(
        lambda: exclusions.create(migrated_engine, USER, ExclusionForm(None, "  ", "refused"), NOW)
    )
    assert ("term", "exclusion_target_both") in codes(
        lambda: exclusions.create(migrated_engine, USER, ExclusionForm(lardons, "porc", "refused"), NOW)
    )
    assert any(
        f == "kind"
        for f, _ in codes(
            lambda: exclusions.create(migrated_engine, USER, ExclusionForm(None, "x", "banned"), NOW)
        )
    )
    assert any(
        f == "kind"
        for f, _ in codes(
            lambda: exclusions.create(migrated_engine, USER, ExclusionForm(None, "x", None), NOW)
        )
    )
    assert codes(
        lambda: exclusions.create(migrated_engine, USER, ExclusionForm(None, "x" * 61, "refused"), NOW)
    )
    assert exclusions.list_exclusions(migrated_engine, USER) == []


def test_a_foreign_or_unknown_food_is_not_found(migrated_engine: Engine) -> None:
    theirs = food(migrated_engine, "Secret", user=OTHER)
    for food_id in (theirs, 999):
        with pytest.raises(NotFoundError):
            exclusions.create(migrated_engine, USER, ExclusionForm(food_id, None, "refused"), NOW)
    assert exclusions.list_exclusions(migrated_engine, USER) == []


def test_an_archived_food_can_be_excluded_and_is_shown_archived(migrated_engine: Engine) -> None:
    old = food(migrated_engine, "Vieux")
    foods.set_archived(migrated_engine, USER, old, NOW)
    view = exclusions.create(migrated_engine, USER, ExclusionForm(old, None, "limited"), NOW)
    assert view.archived is True
    assert matches(migrated_engine, old) == {old: ("limited", view.id, None)}
    assert [f.id for f in exclusions.search_foods(migrated_engine, USER, "vieux")] == [old]


def test_the_list_orders_refused_before_limited(migrated_engine: Engine) -> None:
    limited = add(migrated_engine, term="sucre", kind="limited")
    refused = add(migrated_engine, term="porc", kind="refused")
    assert [e.id for e in exclusions.list_exclusions(migrated_engine, USER)] == [refused, limited]


def test_set_kind_changes_only_the_kind(migrated_engine: Engine) -> None:
    exclusion = add(migrated_engine, term="porc", kind="limited")
    view = exclusions.set_kind(migrated_engine, USER, exclusion, "refused")
    assert (view.kind, view.term) == ("refused", "porc")
    assert any(
        f == "kind" for f, _ in codes(lambda: exclusions.set_kind(migrated_engine, USER, exclusion, "nope"))
    )
    assert exclusions.list_exclusions(migrated_engine, USER)[0].kind == "refused"
    for user, exclusion_id in ((OTHER, exclusion), (USER, 999)):
        with pytest.raises(NotFoundError):
            exclusions.set_kind(migrated_engine, user, exclusion_id, "limited")


def test_removal_is_soft_untags_and_frees_the_target(migrated_engine: Engine) -> None:
    lardons = food(migrated_engine, "Lardons")
    exclusion = add(migrated_engine, food_id=lardons)
    assert matches(migrated_engine, lardons)
    removed = exclusions.delete(migrated_engine, USER, exclusion, NOW)
    assert removed.target == "Lardons"
    assert matches(migrated_engine, lardons) == {}
    assert exclusions.list_exclusions(migrated_engine, USER) == []
    with migrated_engine.connect() as connection:
        deleted_at = connection.execute(sa.select(schema.food_exclusion.c.deleted_at)).scalar_one()
    assert deleted_at is not None  # the row is kept (invariant 8)
    with pytest.raises(NotFoundError):
        exclusions.delete(migrated_engine, USER, exclusion, NOW)
    with pytest.raises(NotFoundError):
        exclusions.set_kind(migrated_engine, USER, exclusion, "limited")
    add(migrated_engine, food_id=lardons, kind="limited")  # can be excluded again
    with pytest.raises(NotFoundError):
        exclusions.delete(
            migrated_engine, OTHER, exclusions.list_exclusions(migrated_engine, USER)[0].id, NOW
        )


def test_matches_by_food_id_and_by_alias_and_term_word_prefix(migrated_engine: Engine) -> None:
    lardons = food(migrated_engine, "Lardons fumés")
    foods.add_alias(migrated_engine, USER, lardons, "porc fumé")
    chop = food(migrated_engine, "Côte de porcs")
    plain = food(migrated_engine, "Lentilles")
    by_id = add(migrated_engine, food_id=plain)
    by_term = add(migrated_engine, term="porc", kind="limited")
    found = matches(migrated_engine, lardons, chop, plain)
    assert found == {
        lardons: ("limited", by_term, None),  # through its alias
        chop: ("limited", by_term, None),  # « porc » is a prefix of « porcs »
        plain: ("refused", by_id, None),  # refused outranks limited
    }


def test_a_term_is_not_a_substring_match(migrated_engine: Engine) -> None:
    sport = food(migrated_engine, "Fruit rapport")  # contains « port » inside a word only
    add(migrated_engine, term="port")
    assert matches(migrated_engine, sport) == {}


def test_a_recipe_matches_through_its_live_ingredients_only(migrated_engine: Engine) -> None:
    lardons = food(migrated_engine, "Lardons fumés")
    foods.add_alias(migrated_engine, USER, lardons, "porc fumé")
    pasta = food(migrated_engine, "Pâtes")
    recipe = recipes.create(migrated_engine, USER, RecipeForm("Carbonara", "2", None), NOW)
    bacon_item = recipes.add_item(migrated_engine, USER, recipe, lardons, "100")
    recipes.add_item(migrated_engine, USER, recipe, pasta, "200")
    by_term = add(migrated_engine, term="porc", kind="limited")
    assert matches(migrated_engine, recipe) == {recipe: ("limited", by_term, "Lardons fumés")}
    recipes.remove_item(migrated_engine, USER, recipe, bacon_item, NOW)
    assert matches(migrated_engine, recipe) == {}


def test_a_recipe_matches_a_food_exclusion_through_an_ingredient_and_a_direct_hit_wins(
    migrated_engine: Engine,
) -> None:
    egg = food(migrated_engine, "Oeufs")
    flour = food(migrated_engine, "Farine")
    cake = recipes.create(migrated_engine, USER, RecipeForm("Gâteau", "4", None), NOW)
    recipes.add_item(migrated_engine, USER, cake, egg, "100")
    recipes.add_item(migrated_engine, USER, cake, flour, "100")
    via_egg = add(migrated_engine, food_id=egg, kind="limited")
    assert matches(migrated_engine, cake) == {cake: ("limited", via_egg, "Oeufs")}
    direct = add(migrated_engine, term="gateau", kind="limited")  # same kind: direct beats ingredient
    assert matches(migrated_engine, cake)[cake][1] == direct
    assert matches(migrated_engine, cake)[cake][2] is None  # a direct match outranks the ingredient one


def test_matches_is_empty_without_exclusion_or_ids_and_ignores_other_users(migrated_engine: Engine) -> None:
    item = food(migrated_engine, "Lardons")
    assert matches(migrated_engine, item) == {}
    exclusions.create(migrated_engine, OTHER, ExclusionForm(None, "lardons", "refused"), NOW)
    assert matches(migrated_engine, item) == {}  # another user's exclusion
    add(migrated_engine, term="lardons")
    assert matches(migrated_engine) == {}
    assert matches(migrated_engine, item, item, 999) == {
        item: ("refused", 2, None)
    }  # duplicates and unknown ids


def test_matches_takes_at_most_three_queries_for_fifty_ids(migrated_engine: Engine) -> None:
    ids = [food(migrated_engine, f"Aliment {i}") for i in range(40)]
    recipe_ids = []
    for i in range(10):
        recipe = recipes.create(migrated_engine, USER, RecipeForm(f"Recette {i}", "2", None), NOW)
        recipes.add_item(migrated_engine, USER, recipe, ids[i], "100")
        recipe_ids.append(recipe)
    add(migrated_engine, term="aliment 3")
    counter: list[str] = []

    def count(*args: object) -> None:
        counter.append(str(args[2]))

    event.listen(migrated_engine, "before_cursor_execute", count)
    try:
        found = matches(migrated_engine, *ids, *recipe_ids)
    finally:
        event.remove(migrated_engine, "before_cursor_execute", count)
    selects = [s for s in counter if s.lstrip().upper().startswith("SELECT")]
    assert len(selects) <= 3, selects
    assert ids[3] in found and recipe_ids[3] in found
