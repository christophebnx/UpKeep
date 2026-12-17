"""One year of simulated food log (N3 performance test): 300 foods with one or two portions, 12
recipes of six ingredients, 365 days of four meals with three entries each (about 4 400 entries,
5 % soft-deleted, one in ten a recipe), 200 completed days. Written with Core inserts in one
transaction, deterministic (no random)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain.vocabulary import MEALS
from upkeep.storage import schema

USER = 1
FOODS = 300
RECIPES = 12
INGREDIENTS = 6
DAYS = 365
ENTRIES_PER_MEAL = 3
COMPLETED = 200
LAST_DAY = date(2026, 11, 3)
STAMP = "2026-11-03T18:04:05Z"


@dataclass(frozen=True)
class YearLog:
    """What the builder wrote: the first and last day, the number of entries and live entries."""

    first: date
    last: date
    entries: int
    live: int


def build(engine: Engine) -> YearLog:
    """Write the year and return what it holds."""
    first = LAST_DAY - timedelta(days=DAYS - 1)
    with engine.begin() as connection:
        connection.execute(
            sa.insert(schema.food),
            [
                {
                    "user_id": USER, "name": f"Aliment {i}", "state": "cooked", "source": "manual",
                    "created_at": STAMP, "energy": 50 + i % 400, "protein": 1000 + i % 20000,
                    "carbohydrate": 500 + i % 30000, "fat": i % 9000,
                }
                for i in range(FOODS)
            ],
        )  # fmt: skip
        food_ids = list(connection.execute(sa.select(schema.food.c.id).order_by(schema.food.c.id)).scalars())
        portions = [
            {"food_id": fid, "label": label, "label_key": key, "grams": grams}
            for index, fid in enumerate(food_ids)
            for label, key, grams in [("une portion", "portion", 80 + index % 120)]
            + ([("un bol", "bol", 200)] if index % 2 else [])
        ]
        connection.execute(sa.insert(schema.food_portion), portions)
        connection.execute(
            sa.insert(schema.food),
            [
                {"user_id": USER, "name": f"Recette {i}", "source": "manual", "created_at": STAMP}
                for i in range(RECIPES)
            ],
        )
        recipe_food_ids = list(
            connection.execute(
                sa.select(schema.food.c.id)
                .where(schema.food.c.name.like("Recette %"))
                .order_by(schema.food.c.id)
            ).scalars()
        )
        connection.execute(
            sa.insert(schema.recipe),
            [
                {"food_id": fid, "servings": 2 + i % 5, "cooked_grams": 1000 if i % 2 else None}
                for i, fid in enumerate(recipe_food_ids)
            ],
        )
        recipe_ids = list(
            connection.execute(sa.select(schema.recipe.c.id).order_by(schema.recipe.c.id)).scalars()
        )
        connection.execute(
            sa.insert(schema.recipe_item),
            [
                {
                    "recipe_id": rid,
                    "food_id": food_ids[(r * 7 + k * 13) % FOODS],
                    "grams": 50 + 25 * k,
                    "position": k,
                }
                for r, rid in enumerate(recipe_ids)
                for k in range(INGREDIENTS)
            ],
        )
        rows = []
        for day_index in range(DAYS):
            local = (first + timedelta(days=day_index)).isoformat()
            for m_index, meal in enumerate(MEALS):
                for e_index in range(ENTRIES_PER_MEAL):
                    n = day_index * 12 + m_index * 3 + e_index
                    is_recipe = n % 10 == 0
                    fid = recipe_food_ids[n % RECIPES] if is_recipe else food_ids[(n * 11) % FOODS]
                    rows.append(
                        {
                            "user_id": USER, "local_date": local, "meal": meal, "food_id": fid,
                            "grams": None if is_recipe else 40 + n % 160,
                            "servings": 100 + 50 * (n % 3) if is_recipe else None,
                            "portion_id": None, "precision": "weighed" if n % 3 else "estimated",
                            "created_at": STAMP, "deleted_at": STAMP if n % 20 == 7 else None,
                        }
                    )  # fmt: skip
        connection.execute(sa.insert(schema.food_entry), rows)
        connection.execute(
            sa.insert(schema.quick_entry),
            [
                {
                    "user_id": USER, "local_date": (first + timedelta(days=i)).isoformat(),
                    "meal": "lunch", "label": None, "energy": 700 + i, "protein": 30_000,
                    "created_at": STAMP,
                }
                for i in range(0, DAYS, 3)
            ],
        )  # fmt: skip
        connection.execute(
            sa.insert(schema.food_day),
            [
                {
                    "user_id": USER,
                    "local_date": (first + timedelta(days=i)).isoformat(),
                    "completed_at": STAMP,
                }
                for i in range(COMPLETED)
            ],
        )
    live = sum(row["deleted_at"] is None for row in rows)
    return YearLog(first, LAST_DAY, len(rows), live)
