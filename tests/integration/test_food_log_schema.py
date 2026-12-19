"""CHECK, UNIQUE and foreign key constraints of the 0005 tables on a real database (N3)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.storage import schema

NOW = "2026-11-03T18:04:05Z"


@pytest.fixture
def connection(migrated_engine: Engine) -> Iterator[sa.Connection]:
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


def insert(connection: sa.Connection, table: sa.Table, **values: object) -> int:
    return connection.execute(sa.insert(table).values(values)).inserted_primary_key[0]


def refused(connection: sa.Connection, table: sa.Table, **values: object) -> None:
    savepoint = connection.begin_nested()
    with pytest.raises(sa.exc.IntegrityError):
        connection.execute(sa.insert(table).values(values))
    savepoint.rollback()


def a_food(connection: sa.Connection, name: str = "Lentilles") -> int:
    return insert(connection, schema.food, user_id=1, name=name, created_at=NOW, source="manual")


def entry(food: int, /, **values: object) -> dict[str, object]:
    base = {
        "user_id": 1, "local_date": "2026-11-03", "meal": "lunch", "food_id": food,
        "grams": 100, "precision": "estimated", "created_at": NOW,
    }  # fmt: skip
    return {**base, **values}


@pytest.mark.parametrize("servings", [0, 101, -1])
def test_recipe_servings_between_1_and_100(connection: sa.Connection, servings: int) -> None:
    refused(connection, schema.recipe, food_id=a_food(connection), servings=servings)


@pytest.mark.parametrize("cooked", [0, -5])
def test_recipe_cooked_grams_positive(connection: sa.Connection, cooked: int) -> None:
    refused(connection, schema.recipe, food_id=a_food(connection), servings=4, cooked_grams=cooked)


def test_one_recipe_per_food_and_a_real_food(connection: sa.Connection) -> None:
    food_id = a_food(connection)
    insert(connection, schema.recipe, food_id=food_id, servings=1)
    refused(connection, schema.recipe, food_id=food_id, servings=2)
    refused(connection, schema.recipe, food_id=9999, servings=2)
    insert(connection, schema.recipe, food_id=a_food(connection, "Autre"), servings=100, cooked_grams=1)


def test_recipe_item_checks(connection: sa.Connection) -> None:
    recipe = insert(connection, schema.recipe, food_id=a_food(connection), servings=2)
    ingredient = a_food(connection, "Riz")
    refused(connection, schema.recipe_item, recipe_id=recipe, food_id=ingredient, grams=0, position=0)
    refused(connection, schema.recipe_item, recipe_id=9999, food_id=ingredient, grams=5, position=0)
    refused(connection, schema.recipe_item, recipe_id=recipe, food_id=9999, grams=5, position=0)
    insert(connection, schema.recipe_item, recipe_id=recipe, food_id=ingredient, grams=5, position=0)


@pytest.mark.parametrize(
    "values",
    [
        {"meal": "brunch"},
        {"precision": "guess"},
        {"grams": 0},
        {"grams": None},  # neither quantity
        {"grams": 100, "servings": 100},  # both
        {"grams": None, "servings": 0},
        {"portion_id": 1, "grams": None, "servings": 100},  # a portion needs grams
        {"food_id": 9999},
        {"local_date": None},
    ],
)
def test_entry_checks_refuse_invalid_rows(connection: sa.Connection, values: dict[str, object]) -> None:
    food_id = a_food(connection)
    portion = insert(
        connection, schema.food_portion, food_id=food_id, label="un bol", label_key="bol", grams=200
    )
    row = entry(food_id, **values)
    if row.get("portion_id") == 1:
        row["portion_id"] = portion
    refused(connection, schema.food_entry, **row)


def test_entry_accepts_valid_rows(connection: sa.Connection) -> None:
    food_id = a_food(connection)
    portion = insert(
        connection, schema.food_portion, food_id=food_id, label="un bol", label_key="bol", grams=200
    )
    for meal in ("breakfast", "lunch", "snack", "dinner"):
        insert(connection, schema.food_entry, **entry(food_id, meal=meal))
    insert(
        connection,
        schema.food_entry,
        **entry(food_id, precision="weighed", portion_id=portion, portion_count=100, grams=200),
    )
    insert(connection, schema.food_entry, **entry(food_id, grams=None, servings=50))
    insert(connection, schema.food_entry, **entry(food_id, deleted_at=NOW))
    refused(connection, schema.food_entry, **entry(food_id, portion_id=9999, portion_count=100))


def test_food_day_is_unique_per_user_and_date(connection: sa.Connection) -> None:
    insert(connection, schema.food_day, user_id=1, local_date="2026-11-03", completed_at=NOW)
    insert(connection, schema.food_day, user_id=2, local_date="2026-11-03")
    insert(connection, schema.food_day, user_id=1, local_date="2026-11-04", completed_at=None)
    refused(connection, schema.food_day, user_id=1, local_date="2026-11-03")
